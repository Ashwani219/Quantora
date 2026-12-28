from datetime import datetime, timedelta, timezone
from unittest import TestCase

from quantforge.chart_types import make_chart


def bars(closes, *, spread=1):
    first = datetime(2026, 1, 5, 9, 15, tzinfo=timezone.utc)
    return [
        dict(
            open=close, high=close + spread, low=close - spread, close=close,
            open_time=first + timedelta(minutes=i),
            close_time=first + timedelta(minutes=i + 1), volume=50,
        )
        for i, close in enumerate(closes)
    ]


class ChartTypesTest(TestCase):
    def test_renko_close_only_and_two_brick_reversal(self):
        raw = bars([100, 108, 100, 92, 100, 108], spread=200)
        chart = make_chart(raw, "renko")
        self.assertEqual(
            [(r["open"], r["close"], r["direction"]) for r in chart],
            [(100, 108, "buy"), (100, 92, "sell"), (100, 108, "buy")],
        )
        self.assertEqual([r["close_time"] for r in chart], [raw[i]["close_time"] for i in (1, 3, 5)])

    def test_gap_emits_all_bricks_at_same_source_time_without_volume(self):
        raw = bars([100, 125, 65])
        chart = make_chart(raw, "renko")
        self.assertEqual([r["close"] for r in chart], [108, 116, 124, 108, 100, 92, 84, 76, 68])
        self.assertTrue(all(r["close_time"] == raw[2]["close_time"] for r in chart[3:]))
        self.assertTrue(all("volume" not in r and r["brick_size"] == 8 for r in chart))

    def test_range_reverses_at_one_brick(self):
        chart = make_chart(bars([100, 108, 100]), "range")
        self.assertEqual([r["direction"] for r in chart], ["buy", "sell"])

    def test_atr_uses_only_prior_bars_and_locks_size_within_source(self):
        raw = bars([100, 100, 109, 120])
        raw[2].update(high=200, low=20)
        chart = make_chart(raw, "atr_renko", {"atr_period": 2})
        self.assertEqual([r["brick_size"] for r in chart], [2] * 4)
        self.assertEqual([r["close"] for r in chart], [102, 104, 106, 108])

    def test_prefix_is_invariant_for_all_charts(self):
        raw = bars([100, 108, 109, 94, 105, 120, 100])
        for kind in ("candle", "heikin_ashi", "renko", "range", "atr_renko"):
            with self.subTest(kind=kind):
                full = make_chart(raw, kind, {"atr_period": 2})
                for cutoff in range(1, len(raw)):
                    before = [r for r in full if r["close_time"] <= raw[cutoff - 1]["close_time"]]
                    self.assertEqual(make_chart(raw[:cutoff], kind, {"atr_period": 2}), before)

    def test_heikin_ashi_uses_previous_synthetic_open_and_close(self):
        raw = bars([100, 110])
        raw[0].update(open=96, low=90, high=118)
        chart = make_chart(raw, "heikin_ashi")
        self.assertEqual(
            [(r["open"], r["high"], r["low"], r["close"], r["volume"]) for r in chart],
            [(98, 118, 90, 101, 50), (99.5, 111, 99.5, 110, 50)],
        )

    def test_bad_params_and_runaway_expansion_are_rejected(self):
        for kind, params in (
            ("renko", {"brick_size": 0}),
            ("range", {"range_size": float("nan")}),
            ("atr_renko", {"atr_period": True}),
            ("atr_renko", {"atr_multiplier": -1}),
            ("renko", {"brick_size": 0.0001}),
        ):
            with self.subTest(kind=kind, params=params), self.assertRaises(ValueError):
                make_chart(bars([100, 110]), kind, params)
