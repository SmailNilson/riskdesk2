#!/usr/bin/env python3
"""Grade AI verdicts on recorded alerts. See README.md for the method."""
import argparse
import json
from collections import Counter
from functools import lru_cache

import core
import load

POINT_VALUE = 2.0       # MNQ, dollars per point
COSTS = (2.0, 10.0)     # dollars per round trip: reference, stress
MAX_PRICE_GAP = 30.0    # points between the snapshot price and the candle
MIN_APPROVED = 30
DAY = 86400
VARIANTS = {
    "reference": {},
    "entry at alert time": {"entry_at": "alert_ts"},
    "stop 2 / target 3 ATR": {"stop": 2.0, "target": 3.0},
    "ATR on 1h bars": {"atr_step": 3600},
}


def evaluate(tape, situations, take, entry_at="verdict_ts", stop=1.5, target=2.25, atr_step=600):
    atr = core.Atr(tape, atr_step)

    @lru_cache(maxsize=None)
    def points(i, side):
        a = atr.at(tape.times[i])
        return core.simulate(tape, i, side, stop * a, target * a) if a else None

    rows, excluded = [], Counter()
    for s in situations:
        i = tape.entry_index(s[entry_at])
        if i is None:
            excluded["market closed or closing"] += 1
            continue
        bar = tape.at(s["alert_ts"])
        price = s["snapshot_price"]
        if bar is None or price is None or not bar.low - MAX_PRICE_GAP <= price <= bar.high + MAX_PRICE_GAP:
            excluded["stale or missing snapshot price"] += 1
            continue
        trade = points(i, s["side"])
        if trade is None:
            excluded["no ATR or no exit on the tape"] += 1
            continue
        around = [t.points for t in (points(j, s["side"]) for j in core.neighbours(tape, i)) if t]
        if not around:
            excluded["no neighbouring entry"] += 1
            continue
        rows.append({"id": s["id"], "side": s["side"], "day": core.trading_day(trade.entry_ts),
                     "take": take[s["id"]], "trade": trade,
                     "gross": trade.points * POINT_VALUE, "control": core.mean(around) * POINT_VALUE})
    rows.sort(key=lambda r: (r["trade"].entry_ts, r["id"]))
    return rows, dict(excluded)


def grade(rows):
    """Aggregates only: nothing here identifies a single alert."""
    def stats(group):
        return {f"net_at_${c:g}": core.summary([r["gross"] - c for r in group]) for c in COSTS}

    approved = [r for r in rows if r["take"]]
    refused = [r for r in rows if not r["take"]]
    sides = {r["side"] for r in approved}
    comparable = [r for r in rows if r["side"] in sides]
    vs_control = [(r["day"], r["gross"] - r["control"]) for r in refused]
    lo, hi = core.day_bootstrap(vs_control) if vs_control else (None, None)
    pick = core.same_day_pick_test([(r["day"], r["gross"], r["take"]) for r in comparable])
    return {
        "days": len({r["day"] for r in rows}),
        "without_ai_all_alerts": stats(rows),
        "with_ai_approved_only": stats(approved),
        "refused": stats(refused),
        "refused_same_side_as_approved": stats([r for r in comparable if not r["take"]]),
        "one_position_without_ai": stats([rows[i] for i in core.one_at_a_time([r["trade"] for r in rows])]),
        "one_position_with_ai": stats([approved[i] for i in core.one_at_a_time([r["trade"] for r in approved])]),
        "exits": dict(Counter(r["trade"].reason for r in rows)),
        "approvals_vs_random_pick": pick,
        "refused_minus_neighbours": {"mean": core.mean([v for _, v in vs_control]), "low": lo, "high": hi},
        "approvals_helped": bool(pick and pick["p_value"] < 0.05 and len(approved) >= MIN_APPROVED),
        "refusals_helped": bool(vs_control and hi < 0),
    }


def show(name, result):
    print(f"\n== {name} ({result['days']} days)")
    print(f"{'group':<32}{'n':>5}{'win%':>7}{'PF':>7}{'$/trade':>9}{'total $':>10}{'max DD $':>10}{'$/tr @10':>10}")
    ref, stress = (f"net_at_${c:g}" for c in COSTS)
    for key in ("without_ai_all_alerts", "with_ai_approved_only", "refused", "refused_same_side_as_approved",
                "one_position_without_ai", "one_position_with_ai"):
        s = result[key][ref]
        if not s["n"]:
            print(f"{key:<32}{0:>5}")
            continue
        pf = f"{s['profit_factor']:.2f}" if s["profit_factor"] is not None else "-"
        print(f"{key:<32}{s['n']:>5}{100 * s['win_rate']:>7.1f}{pf:>7}{s['mean']:>9.2f}{s['total']:>10.0f}"
              f"{s['max_drawdown']:>10.0f}{result[key][stress]['mean']:>10.2f}")
    p, r = result["approvals_vs_random_pick"], result["refused_minus_neighbours"]
    if p:
        print(f"approvals: {p['observed']:+.2f} $/trade gross, random pick same days {p['random_mean']:+.2f}, "
              f"p={p['p_value']:.3f} -> helped: {result['approvals_helped']}")
    if r["mean"] is not None:
        print(f"refusals: {r['mean']:+.2f} $/trade vs neighbouring entries, 95% [{r['low']:+.2f}, {r['high']:+.2f}]"
              f" -> helped: {result['refusals_helped']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verdicts", help="JSON lines file of another model's verdicts")
    ap.add_argument("--json", help="write the aggregates to this file")
    args = ap.parse_args()

    situations = load.situations()
    if not situations:
        raise SystemExit("No recorded verdict found.")
    take = (core.load_verdicts(args.verdicts, [s["id"] for s in situations]) if args.verdicts
            else {s["id"]: s["verdict"].startswith("Trade Validé") for s in situations})
    tape = core.Tape(load.candles(min(s["alert_ts"] for s in situations) - 7 * DAY,
                                  max(s["verdict_ts"] for s in situations) + 3 * DAY))
    print(f"{len(situations)} situations, {sum(take.values())} approved, {len(tape.bars)} 1m bars")

    out = {}
    for name, options in VARIANTS.items():
        rows, excluded = evaluate(tape, situations, take, **options)
        out[name] = {"excluded": excluded, **grade(rows)}
        show(name, out[name])
        print(f"excluded: {excluded}")
    if args.json:
        with open(args.json, "w") as f:
            json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()
