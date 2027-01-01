"""Pure logic of the AI verdict harness: candles in, trades and statistics out. No I/O but load_verdicts."""
import json
import random
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import NamedTuple
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
BAR_SECONDS = 60
MAX_ENTRY_WAIT = 5 * 60
MAX_TAPE_HOLE = 30 * 60
CONTROL_WINDOW = 2 * 3600
ATR_PERIOD = 14


class Bar(NamedTuple):
    ts: int  # bucket start, epoch seconds UTC
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Trade:
    side: str
    entry_ts: int
    exit_ts: int
    entry: float
    exit: float
    points: float
    reason: str  # TP, SL, EOD (16:55 ET) or GAP (market closed early)


@lru_cache(maxsize=None)
def _trading_date(hour_ts):
    """CME trading day of a clock hour: 17:00 ET belongs to the next day."""
    local = datetime.fromtimestamp(hour_ts, timezone.utc).astimezone(NEW_YORK)
    return local.date() + timedelta(days=1 if local.hour >= 17 else 0)


def trading_day(ts):
    return _trading_date(ts - ts % 3600).isoformat()


@lru_cache(maxsize=None)
def _flat_ts(day):
    return int(datetime(day.year, day.month, day.day, 16, 55, tzinfo=NEW_YORK).timestamp())


def flat_ts(ts):
    """16:55 ET of the trading day that contains ts."""
    return _flat_ts(_trading_date(ts - ts % 3600))


class Tape:
    def __init__(self, bars):
        self.bars = sorted(bars)
        self.times = [b.ts for b in self.bars]

    def entry_index(self, ts):
        """First bar starting at or after ts, or None when the market is closed or closing."""
        i = bisect_left(self.times, ts)
        if i == len(self.bars) or self.times[i] - ts > MAX_ENTRY_WAIT:
            return None
        return i if self.tradable(i) else None

    def tradable(self, i):
        return self.times[i] < flat_ts(self.times[i])

    def at(self, ts):
        """Bar containing ts, or None."""
        i = bisect_right(self.times, ts) - 1
        return self.bars[i] if i >= 0 and ts < self.times[i] + BAR_SECONDS else None


def simulate(tape, i, side, stop_distance, target_distance):
    """Enter at the open of bar i. Returns None if the tape ends before the exit."""
    sign = 1 if side == "LONG" else -1
    entry_bar = tape.bars[i]
    entry = entry_bar.open
    stop = entry - sign * stop_distance
    target = entry + sign * target_distance
    flat = flat_ts(entry_bar.ts)

    def close(price, ts, reason):
        return Trade(side, entry_bar.ts, ts, entry, price, sign * (price - entry), reason)

    previous = None
    for j in range(i, len(tape.bars)):
        bar = tape.bars[j]
        if previous and bar.ts - previous.ts > MAX_TAPE_HOLE:
            return close(previous.close, previous.ts + BAR_SECONDS, "GAP")
        if bar.ts >= flat:
            return close(bar.open, bar.ts, "EOD")
        adverse, favourable = (bar.low, bar.high) if sign > 0 else (bar.high, bar.low)
        if sign * (adverse - stop) <= 0:  # checked first: a bar touching both is a loss
            fill = bar.open if sign * (bar.open - stop) < 0 else stop
            return close(fill, bar.ts + BAR_SECONDS, "SL")
        if sign * (favourable - target) >= 0:
            return close(target, bar.ts + BAR_SECONDS, "TP")
        previous = bar
    return None


class Atr:
    """Wilder ATR on bars aggregated from the 1m tape; only bars closed by the asked time are used."""

    def __init__(self, tape, step):
        buckets = {}
        for b in tape.bars:
            key = b.ts - b.ts % step
            o = buckets.get(key)
            buckets[key] = (max(o[0], b.high), min(o[1], b.low), b.close) if o else (b.high, b.low, b.close)
        self.closed_at, self.values = [], []
        previous_close, atr, seed = None, None, []
        for key in sorted(buckets):
            high, low, last = buckets[key]
            true_range = high - low
            if previous_close is not None:
                true_range = max(true_range, abs(high - previous_close), abs(low - previous_close))
            previous_close = last
            if atr is None:
                seed.append(true_range)
                if len(seed) == ATR_PERIOD:
                    atr = sum(seed) / ATR_PERIOD
            else:
                atr += (true_range - atr) / ATR_PERIOD
            self.closed_at.append(key + step)
            self.values.append(atr)

    def at(self, ts):
        i = bisect_right(self.closed_at, ts) - 1
        return self.values[i] if i >= 0 else None


def neighbours(tape, i):
    """Every other tradable bar within the control window, in the same session as bar i."""
    ts = tape.times[i]
    lo = bisect_left(tape.times, ts - CONTROL_WINDOW)
    hi = bisect_right(tape.times, ts + CONTROL_WINDOW)
    day = trading_day(ts)
    return [j for j in range(lo, hi)
            if j != i and trading_day(tape.times[j]) == day and tape.tradable(j)]


def mean(values):
    return sum(values) / len(values) if values else None


def summary(pnl):
    gains = sum(v for v in pnl if v > 0)
    losses = -sum(v for v in pnl if v < 0)
    peak = equity = drawdown = 0.0
    for v in pnl:
        equity += v
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return {
        "n": len(pnl),
        "win_rate": sum(v > 0 for v in pnl) / len(pnl) if pnl else None,
        "profit_factor": gains / losses if losses else None,
        "mean": mean(pnl),
        "total": sum(pnl),
        "max_drawdown": drawdown,
    }


def same_day_pick_test(rows, draws=20000, seed=7):
    """rows: (day, value, approved). Chance that picking as many at random on the same days does as well."""
    days = defaultdict(lambda: ([], 0))
    for day, value, approved in rows:
        values, k = days[day]
        days[day] = (values + [value], k + approved)
    n = sum(k for _, k in days.values())
    if not n:
        return None
    observed = sum(v for _, v, approved in rows if approved) / n
    rng = random.Random(seed)
    picks = [(values, k) for values, k in days.values() if k]
    results = [sum(sum(rng.sample(values, k)) for values, k in picks) / n for _ in range(draws)]
    as_good = sum(r >= observed - 1e-9 for r in results)
    return {"observed": observed, "random_mean": mean(results), "p_value": (as_good + 1) / (draws + 1)}


def day_bootstrap(rows, draws=10000, seed=7):
    """rows: (day, value). 95% interval of the mean, resampling whole days."""
    days = defaultdict(list)
    for day, value in rows:
        days[day].append(value)
    totals = [(sum(v), len(v)) for v in days.values()]
    rng = random.Random(seed)
    means = []
    for _ in range(draws):
        sample = rng.choices(totals, k=len(totals))
        means.append(sum(s for s, _ in sample) / sum(n for _, n in sample))
    means.sort()
    return means[int(0.025 * draws)], means[int(0.975 * draws) - 1]


def one_at_a_time(trades):
    """Indices kept when a new entry is skipped while a position is open. trades in entry order."""
    kept, busy_until = [], None
    for i, t in enumerate(trades):
        if busy_until is None or t.entry_ts >= busy_until:
            kept.append(i)
            busy_until = t.exit_ts
    return kept


def load_verdicts(path, ids):
    """JSON lines {"id": 123, "take": true}. Every graded situation needs a verdict."""
    verdicts = {}
    with open(path) as f:
        for line in filter(str.strip, f):
            row = json.loads(line)
            if not isinstance(row["take"], bool):
                raise ValueError(f"verdict {row['id']}: 'take' must be true or false")
            verdicts[row["id"]] = row["take"]
    missing = [i for i in ids if i not in verdicts]
    if missing:
        raise ValueError(f"{len(missing)} situations missing from {path}, e.g. {missing[:5]}")
    return verdicts
