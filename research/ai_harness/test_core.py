import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import core  # noqa: E402


def ts(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp())


def bars(start, ohlc, step=60):
    return [core.Bar(ts(start) + i * step, *map(float, b)) for i, b in enumerate(ohlc)]


FLAT = (100, 100.5, 99.5, 100)


class ExitTest(unittest.TestCase):
    """Entry at 100, stop distance 2, target distance 3."""

    def run_trade(self, ohlc, side="LONG", start="2026-03-30 14:00"):
        return core.simulate(core.Tape(bars(start, ohlc)), 0, side, 2.0, 3.0)

    def test_long_target(self):
        t = self.run_trade([FLAT, (100, 103, 99.9, 102)])
        self.assertEqual((t.reason, t.points), ("TP", 3.0))

    def test_short_target(self):
        t = self.run_trade([FLAT, (100, 100.1, 97, 98)], "SHORT")
        self.assertEqual((t.reason, t.points), ("TP", 3.0))

    def test_stop(self):
        t = self.run_trade([FLAT, (100, 100.2, 98, 99)])
        self.assertEqual((t.reason, t.points), ("SL", -2.0))

    def test_bar_touching_both_is_a_loss(self):
        t = self.run_trade([FLAT, (100, 104, 97, 100)])
        self.assertEqual((t.reason, t.points), ("SL", -2.0))

    def test_entry_bar_itself_can_stop_out(self):
        self.assertEqual(self.run_trade([(100, 100, 97, 99)]).reason, "SL")

    def test_gap_through_stop_fills_at_the_worse_open(self):
        self.assertEqual(self.run_trade([FLAT, (95, 96, 94, 95)]).points, -5.0)
        self.assertEqual(self.run_trade([FLAT, (106, 107, 105, 106)], "SHORT").points, -6.0)

    def test_gap_through_target_is_not_credited_beyond_it(self):
        self.assertEqual(self.run_trade([FLAT, (110, 111, 109, 110)]).points, 3.0)

    def test_hole_in_the_tape_exits_at_last_price(self):
        b = bars("2026-04-03 13:10", [FLAT, (100, 101, 100, 101)])
        b += bars("2026-04-05 22:00", [(50, 50, 50, 50)])
        t = core.simulate(core.Tape(b), 0, "LONG", 2.0, 3.0)
        self.assertEqual((t.reason, t.points), ("GAP", 1.0))

    def test_end_of_tape_leaves_no_result(self):
        self.assertIsNone(self.run_trade([FLAT, FLAT]))


class SessionTest(unittest.TestCase):
    def test_flat_time_follows_daylight_saving(self):
        self.assertEqual(core.flat_ts(ts("2026-01-15 15:00")), ts("2026-01-15 21:55"))  # EST
        self.assertEqual(core.flat_ts(ts("2026-03-30 15:00")), ts("2026-03-30 20:55"))  # EDT

    def test_evening_belongs_to_the_next_trading_day(self):
        self.assertEqual(core.flat_ts(ts("2026-03-30 22:30")), ts("2026-03-31 20:55"))

    def test_trading_day_across_utc_midnight(self):
        self.assertEqual(core.trading_day(ts("2026-03-30 20:30")), "2026-03-30")
        self.assertEqual(core.trading_day(ts("2026-03-30 21:00")), "2026-03-31")  # 17:00 ET
        self.assertEqual(core.trading_day(ts("2026-03-31 03:00")), "2026-03-31")

    def test_sunday_evening_belongs_to_monday(self):
        self.assertEqual(core.trading_day(ts("2026-03-29 22:30")), "2026-03-30")

    def test_position_is_closed_at_1655_et(self):
        t = core.simulate(core.Tape(bars("2026-03-30 20:53", [FLAT, FLAT, (101, 101, 101, 101)])),
                          0, "LONG", 2.0, 3.0)
        self.assertEqual((t.reason, t.points, t.exit_ts), ("EOD", 1.0, ts("2026-03-30 20:55")))


class EntryTest(unittest.TestCase):
    def setUp(self):
        self.tape = core.Tape(bars("2026-03-30 14:00", [FLAT] * 5))

    def test_enters_on_the_first_bar_after_the_verdict(self):
        self.assertEqual(self.tape.entry_index(ts("2026-03-30 14:01") + 1), 2)
        self.assertEqual(self.tape.entry_index(ts("2026-03-30 14:01")), 1)

    def test_closed_market_is_rejected(self):
        self.assertIsNone(self.tape.entry_index(ts("2026-03-30 13:54")))
        self.assertIsNone(self.tape.entry_index(ts("2026-03-30 14:30")))

    def test_last_minutes_of_the_session_are_rejected(self):
        tape = core.Tape(bars("2026-03-30 20:50", [FLAT] * 10))
        self.assertIsNotNone(tape.entry_index(ts("2026-03-30 20:54")))
        self.assertIsNone(tape.entry_index(ts("2026-03-30 20:55")))


class AtrTest(unittest.TestCase):
    def test_uses_only_bars_closed_before_entry(self):
        calm = [(100, 101, 99, 100)] * (10 * 20)
        wild = [(100, 200, 50, 100)] * 10
        tape = core.Tape(bars("2026-03-30 10:00", calm + wild))
        wild_start = ts("2026-03-30 10:00") + 200 * 60
        atr = core.Atr(tape, 600)
        self.assertAlmostEqual(atr.at(wild_start), 2.0)
        self.assertAlmostEqual(atr.at(wild_start + 599), 2.0)
        self.assertGreater(atr.at(wild_start + 600), 2.0)

    def test_needs_fourteen_bars(self):
        atr = core.Atr(core.Tape(bars("2026-03-30 10:00", [FLAT] * 100)), 600)
        self.assertIsNone(atr.at(ts("2026-03-30 11:40")))


class StatsTest(unittest.TestCase):
    def test_summary(self):
        s = core.summary([10.0, -5.0, -5.0, 20.0])
        self.assertEqual((s["n"], s["win_rate"], s["profit_factor"], s["total"]), (4, 0.5, 3.0, 20.0))
        self.assertEqual(s["max_drawdown"], 10.0)
        self.assertEqual(core.summary([])["n"], 0)

    def test_same_day_pick_is_not_fooled_by_a_good_day(self):
        # Every approval is on the good day, but is average within that day.
        rows = [("good", 10.0, i < 5) for i in range(10)] + [("bad", -10.0, False)] * 10
        self.assertEqual(core.same_day_pick_test(rows, draws=500)["p_value"], 1.0)

    def test_same_day_pick_detects_real_selection(self):
        rows = [(d, 10.0 if i < 2 else -10.0, i < 2) for d in "abcde" for i in range(10)]
        self.assertLess(core.same_day_pick_test(rows, draws=2000)["p_value"], 0.01)

    def test_day_bootstrap_is_wider_than_pretending_independence(self):
        by_day = [(d, v) for d, v in zip("abcdef", (5, -5, 4, -4, 6, -6)) for _ in range(50)]
        alone = [(str(i), v) for i, (_, v) in enumerate(by_day)]
        lo, hi = core.day_bootstrap(by_day, draws=1000)
        lo2, hi2 = core.day_bootstrap(alone, draws=1000)
        self.assertGreater(hi - lo, 3 * (hi2 - lo2))

    def test_one_position_at_a_time(self):
        mk = lambda a, b: core.Trade("LONG", a, b, 100.0, 100.0, 0.0, "EOD")
        self.assertEqual(core.one_at_a_time([mk(0, 10), mk(5, 6), mk(10, 20)]), [0, 2])


class VerdictFileTest(unittest.TestCase):
    def load(self, lines, ids):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(json.dumps(x) for x in lines))
        try:
            return core.load_verdicts(f.name, ids)
        finally:
            os.unlink(f.name)

    def test_reads_verdicts(self):
        got = self.load([{"id": 1, "take": True}, {"id": 2, "take": False}], [1, 2])
        self.assertEqual(got, {1: True, 2: False})

    def test_refuses_an_incomplete_file(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            self.load([{"id": 1, "take": True}], [1, 2])

    def test_refuses_a_non_boolean_verdict(self):
        with self.assertRaisesRegex(ValueError, "true or false"):
            self.load([{"id": 1, "take": "false"}], [1])


if __name__ == "__main__":
    unittest.main()
