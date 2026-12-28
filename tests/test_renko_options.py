import unittest
from datetime import datetime, timedelta

from quantforge.india import IST
from quantforge.renko_options import run_renko_options


def underlying():
    rows = [(9, 15, 25400, 25400), (9, 18, 25400, 25432),
            (9, 21, 25432, 25372), (9, 24, 25372, 25372),
            (15, 15, 25372, 25372)]
    return [
        dict(open_time=stamp, close_time=stamp + timedelta(minutes=3),
             open=opening, close=close, high=max(opening, close), low=min(opening, close))
        for hour, minute, opening, close in rows
        for stamp in [datetime(2026, 1, 5, hour, minute, tzinfo=IST)]
    ]


def premium(rows):
    header = "timestamp,symbol,expiry,expiry_type,strike,right,open,high,low,close\n"
    return header + "".join(
        f"2026-01-05 {clock},NIFTY,{expiry},weekly,{strike},{right},{value},{value},{value},{value}\n"
        for clock, expiry, strike, right, value in rows
    )


CURRENT = "2026-01-06"
NEXT = "2026-01-13"
QUOTES = [("09:21", CURRENT, 25450, "CE", 82), ("09:24", CURRENT, 25450, "CE", 73),
          ("09:24", CURRENT, 25350, "PE", 109), ("15:15", CURRENT, 25350, "PE", 133)]


class RenkoOptionsTest(unittest.TestCase):
    def run_strategy(self, rows=QUOTES, bars=None, **settings):
        return run_renko_options(underlying() if bars is None else bars, premium(rows),
                                 {"weekly_expiries": [CURRENT, NEXT], **settings})

    def test_exact_opens_reversal_and_square_off(self):
        result = self.run_strategy()
        self.assertEqual([(f["side"], f["right"], f["price"]) for f in result["fills"]],
                         [("buy", "CE", 82), ("sell", "CE", 73), ("buy", "PE", 109),
                          ("sell", "PE", 133)])
        self.assertEqual([s["right"] for s in result["signals"]], ["CE", "PE"])
        self.assertEqual(result["summary"]["realized_pnl"], 15)
        self.assertEqual(result["summary"]["open_positions"], 0)

    def test_missing_current_quote_never_substitutes_future_or_next_week(self):
        result = self.run_strategy([("09:21", NEXT, 25450, "CE", 7),
                                    ("09:22", CURRENT, 25450, "CE", 8), *QUOTES[1:]])
        self.assertEqual([(f["right"], f["side"]) for f in result["fills"]],
                         [("PE", "buy"), ("PE", "sell")])
        self.assertIn("missing exact weekly ATM CE", result["warnings"][0])

    def test_missing_reversal_premium_never_opens_the_other_side(self):
        result = self.run_strategy([QUOTES[0], *QUOTES[2:]])
        self.assertEqual(len(result["fills"]), 1)
        self.assertEqual(result["summary"]["open_positions"], 1)
        self.assertTrue(any("missing exact square_off premium" in w for w in result["warnings"]))

    def test_disabled_pe_still_exits_held_ce_on_reversal(self):
        result = self.run_strategy(enable_pe=False)
        self.assertEqual([(f["side"], f["right"]) for f in result["fills"]],
                         [("buy", "CE"), ("sell", "CE")])

    def test_missing_cutoff_leaves_position_unresolved(self):
        result = self.run_strategy(bars=underlying()[:-1])
        self.assertEqual(result["summary"]["open_positions"], 1)
        self.assertEqual(result["summary"]["realized_pnl"], -9)
        self.assertIn("15:15 underlying", result["warnings"][-1])

    def test_quote_and_bar_extension_do_not_rewrite_prefix(self):
        prefix = self.run_strategy(QUOTES[:1], bars=underlying()[:3])
        full = self.run_strategy()
        self.assertEqual(prefix["fills"], full["fills"][:len(prefix["fills"])])
        self.assertEqual(prefix["signals"], full["signals"])

    def test_delayed_underlying_open_does_not_replay_signal(self):
        base = underlying()
        result = self.run_strategy(bars=[*base[:2], *base[3:]])
        self.assertEqual(result["fills"], [])
        self.assertIn("missing exact next underlying open", result["warnings"][0])
