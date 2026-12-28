"""End-to-end positional voting regressions using synthetic prices only."""
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from quantforge.dashboard import multi_timeframe_request
from quantforge.multi_timeframe import run_multi_timeframe

SILVER = (Path(__file__).resolve().parents[1] / "examples" / "silver_mtf_synthetic.csv").read_text()
SETTINGS = {
    "rules": [{"timeframe": frame, "indicator": "supertrend", "period": 10, "multiplier": 3}
              for frame in ("5m", "10m", "15m", "30m", "1h")],
    "mode": "majority",
    "min_confirmations": 3,
}


class MultiTimeframeTest(unittest.TestCase):
    def test_silver_demo_votes_then_reverses_after_overnight_hold(self):
        result = multi_timeframe_request({"csv_text": SILVER, "settings": SETTINGS})
        self.assertEqual(
            [(f["timestamp"], f["side"], f["price"], f["quantity"], f["reason"]) for f in result["fills"]],
            [
                ("2026-01-05T11:30:00+05:30", "sell", 93850, 1, "entry"),
                ("2026-01-06T09:30:00+05:30", "buy", 93220, 1, "reversal_exit"),
                ("2026-01-06T09:30:00+05:30", "buy", 93220, 1, "reversal_entry"),
            ],
        )
        self.assertIn((3, 2, "long"), {
            (s["buy_votes"], s["sell_votes"], s["direction"]) for s in result["signals"]})
        self.assertEqual(result["summary"]["trade_count"], 1)
        self.assertEqual(result["summary"]["position"], "long")
        self.assertEqual(result["summary"]["realized_pnl"], 630)
        self.assertEqual(result["summary"]["unrealized_pnl"], 2520)

    def test_next_available_open_is_used_when_a_source_bar_is_missing(self):
        raw = "\n".join(line for line in SILVER.splitlines()
                        if not line.startswith("2026-01-06 09:30,"))
        result = run_multi_timeframe(raw, SETTINGS)
        self.assertEqual(
            [(row["timestamp"], row["price"]) for row in result["fills"][1:]],
            [("2026-01-06T09:31:00+05:30", 93223)] * 2,
        )

    def test_prefix_is_unchanged_by_later_candles(self):
        cutoff = "2026-01-06 09:30"
        before = "\n".join(line for line in SILVER.splitlines() if line.partition(",")[0] < cutoff
                           or line.startswith("timestamp"))
        prefix = run_multi_timeframe(before, SETTINGS)
        as_of = run_multi_timeframe(SILVER, {**SETTINGS, "as_of": cutoff})
        self.assertEqual(prefix, as_of)
        self.assertEqual(prefix["signals"][-1]["direction"], "long")
        self.assertEqual(prefix["summary"]["position"], "short")
        self.assertEqual(len(prefix["fills"]), 1)

    def test_and_or_and_majority_differ_with_conflicting_votes(self):
        prices = (100, 100, 100, 90, 91, 91)
        start = datetime(2026, 1, 5, 9)
        raw = "timestamp,open,high,low,close\n" + "\n".join(
            f"{start + timedelta(minutes=i)},{px},{px},{px},{px}" for i, px in enumerate(prices))
        rules = [{"timeframe": "1m", "indicator": "sma", "period": n} for n in (2, 3, 5)]
        expected = {
            "or": ["neutral", "neutral", "neutral", "short", "neutral"],
            "and": ["neutral"] * 5,
            "majority": ["neutral", "neutral", "neutral", "short", "short"],
        }
        for mode, signals in expected.items():
            with self.subTest(mode=mode):
                result = run_multi_timeframe(raw, {"rules": rules, "mode": mode, "min_confirmations": 2})
                self.assertEqual([x["direction"] for x in result["signals"][:5]], signals)

    def test_all_rule_intervals_can_be_combined(self):
        frames = ("1m", "2m", "3m", "5m", "10m", "15m", "30m",
                  "1H", "2H", "4H", "daily", "weekly")
        result = run_multi_timeframe(SILVER, {
            "rules": [{"timeframe": label, "indicator": "sma", "period": 2} for label in frames],
            "mode": "and",
        })
        final = result["signals"][-1]
        self.assertEqual(len(final["votes"]), 12)
        self.assertEqual(final["votes"][-1], {
            "timeframe": "1w", "indicator": "sma", "direction": "neutral",
        })
        self.assertEqual(final["direction"], "neutral")
        self.assertEqual(result["fills"], [])

    def test_envelope_errors_are_explicit(self):
        for invalid in ([], {}, {"csv_text": [], "settings": {}}, {"csv_text": "", "settings": "bad"}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "CSV text"):
                multi_timeframe_request(invalid)
