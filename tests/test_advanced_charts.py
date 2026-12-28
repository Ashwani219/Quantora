"""Test the public lab request and causal indicator alignment."""
import json
import unittest
from pathlib import Path

from quantforge.dashboard import advanced_charts_request


def candles(points):
    return "timestamp,open,high,low,close,volume\n" + "\n".join(
        f"2026-01-05 09:{15 + i:02},{p},{p},{p},{p},1" for i, p in enumerate(points)
    )


class AdvancedChartsTest(unittest.TestCase):
    def test_higher_timeframe_values_arrive_on_completed_close_only(self):
        def run(points):
            return advanced_charts_request({
                "csv_text": candles(points),
                "settings": {"source_timeframe": "1m", "timeframe": "1m",
                             "indicators": [{"name": "obv", "timeframe": "3m"}]},
            })

        full = run([10, 12, 11, 13, 12, 14])
        short = run([10, 12, 11, 13, 12])
        line, = full["indicators"][0]["series"].values()
        prefix, = short["indicators"][0]["series"].values()
        self.assertEqual(line, [None, None, 0, 0, 0, 3])
        self.assertEqual(prefix, line[:-1])
        self.assertEqual(len(full["bars"]), 6)
        json.dumps(full, allow_nan=False)

    def test_cutoff_does_not_confirm_a_later_brick(self):
        settings = {"source_timeframe": "1m", "timeframe": "1m", "chart_type": "renko",
                    "brick_size": 8, "as_of": "2026-01-05 09:17"}
        csv = candles([100, 104, 124])
        result = advanced_charts_request({"csv_text": csv, "settings": settings})
        self.assertEqual(result["bars"], [])
        self.assertTrue(result["warnings"])
        later = advanced_charts_request(
            {"csv_text": csv, "settings": {**settings, "as_of": "2026-01-05 09:18"}})
        self.assertEqual([b["close"] for b in later["bars"]], [108, 116, 124])

    def test_bundled_replay_matches_bricks_but_uses_only_real_premium_open_fields(self):
        samples = Path(__file__).resolve().parents[1] / "examples"
        result = advanced_charts_request({
            "csv_text": (samples / "nifty_renko_underlying.csv").read_text(),
            "premium_csv": (samples / "nifty_renko_premiums.csv").read_text(),
            "settings": {"chart_type": "renko", "renko_options": True,
                         "weekly_expiries": ["2026-01-06", "2026-01-13"]},
        })
        events = result["strategy"]
        self.assertEqual(len(result["bars"]), 10)
        self.assertEqual(len(events["signals"]), 2)
        self.assertTrue(all(x["timestamp"] in {b["timestamp"] for b in result["bars"]}
                            for x in events["signals"]))
        self.assertEqual([(f["right"], f["side"], f["price"]) for f in events["fills"]],
                         [("CE", "buy", 82), ("CE", "sell", 73),
                          ("PE", "buy", 109), ("PE", "sell", 133)])
        self.assertEqual(events["summary"]["realized_pnl"], 15)
        self.assertEqual(events["summary"]["open_positions"], 0)
        self.assertEqual(events["warnings"], [])

    def test_replay_rejects_unmatched_inputs(self):
        with self.assertRaisesRegex(ValueError, "traditional Renko"):
            advanced_charts_request({
                "csv_text": candles([10]), "settings": {"renko_options": True, "chart_type": "range"},
            })
        with self.assertRaisesRegex(ValueError, "optional premiums CSV"):
            advanced_charts_request({"csv_text": "", "settings": {}, "extra": None})
