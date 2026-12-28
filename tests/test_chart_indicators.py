import json
import unittest
from datetime import datetime, timedelta, timezone

from quantforge.chart_indicators import DEFAULTS, calculate_indicators


def bars(prices, volumes=None):
    start = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
    if volumes is None:
        volumes = [10] * len(prices)
    rows = []
    for i, (price, volume) in enumerate(zip(prices, volumes)):
        opened = start + timedelta(minutes=i)
        row = dict(open=price, high=price + 1, low=price - 1, close=price,
                   open_time=opened, close_time=opened + timedelta(minutes=1))
        if volume is not None:
            row["volume"] = volume
        rows.append(row)
    return rows


def calculate(name, data, **params):
    return calculate_indicators(data, [{"name": name, "params": params}])[0]["series"]


class ChartIndicatorTests(unittest.TestCase):
    def test_chandelier(self):
        result = calculate("chandelier", bars([10, 11, 15]), period=2, multiplier=2)
        self.assertEqual(result["long"], [None, 8, 9])
        self.assertEqual(result["short"], [None, 13, 17])

    def test_anchored_vwap(self):
        data = bars([100, 10, 20, 40], [50, 1, 3, None])
        result = calculate("anchored_vwap", data, anchor=data[1]["open_time"].isoformat())
        self.assertEqual(result["value"], [None, 10, 17.5, None])
        self.assertEqual(calculate("anchored_vwap", bars([5], [0]))["value"], [None])

    def test_pivots_candle_and_session(self):
        data = bars([10, 13, 99])
        result = calculate("pivots", data)
        self.assertEqual(result["pivot"], [None, 10, 13])
        self.assertEqual(result["r1"], [None, 11, 14])
        self.assertEqual(result["s1"], [None, 9, 12])
        data[-1]["open_time"] += timedelta(days=1)
        session = calculate("pivots", data, period="session")
        self.assertEqual(session["pivot"][:2], [None, None])
        self.assertAlmostEqual(session["pivot"][2], (14 + 9 + 13) / 3)

    def test_ichimoku_shifts_forward_only(self):
        result = calculate("ichimoku", bars([10, 11, 12, 13, 99]),
                           conversion=1, base=2, span_b=3, displacement=1)
        self.assertEqual(result["base"], [None, 10.5, 11.5, 12.5, 56])
        self.assertEqual(result["span_a"], [None, None, 10.75, 11.75, 12.75])
        self.assertEqual(result["span_b"], [None, None, None, 11, 12])
        self.assertNotIn("chikou", result)

    def test_keltner(self):
        result = calculate("keltner", bars([10, 12, 14]), period=2, atr_period=2, multiplier=2)
        self.assertEqual(result["middle"][:2], [None, 11])
        self.assertAlmostEqual(result["upper"][1], 16)
        self.assertAlmostEqual(result["lower"][1], 6)

    def test_williams(self):
        data = bars([10, 12, 10])
        self.assertEqual(calculate("williams_r", data, period=2)["value"], [None, -25, -75])
        self.assertEqual(calculate("williams_r", [dict(high=10, low=10, close=10)], period=1)["value"], [None])

    def test_cci(self):
        result = calculate("cci", bars([10, 12]), period=2)
        self.assertAlmostEqual(result["value"][1], 66.6666666667)
        self.assertEqual(calculate("cci", bars([10, 10]), period=2)["value"], [None, None])

    def test_mfi_positive_negative_and_missing_volume(self):
        self.assertEqual(calculate("mfi", bars([10, 15, 5]), period=1)["value"], [None, 100, 0])
        self.assertEqual(calculate("mfi", bars([10, 15, 5], [1, None, 1]), period=1)["value"], [None, None, 0])

    def test_obv(self):
        self.assertEqual(calculate("obv", bars([10, 15, 15, 5], [1, 2, 5, 3]))["value"], [0, 2, 2, -1])
        self.assertEqual(calculate("obv", bars([10, 15, 5], [1, None, 1]))["value"], [0, None, None])

    def test_hma(self):
        out = calculate("hma", bars([1, 2, 3, 4, 5, 6]), period=4)["value"]
        self.assertEqual(out[:4], [None] * 4)
        self.assertAlmostEqual(out[4], 5)

    def test_dema(self):
        out = calculate("dema", bars([1, 2, 3, 4]), period=2)["value"]
        self.assertEqual(out[:2], [None, None])
        self.assertAlmostEqual(out[2], 3)

    def test_tema(self):
        out = calculate("tema", bars([1, 2, 3, 4]), period=2)["value"]
        self.assertEqual(out[:3], [None, None, None])
        self.assertAlmostEqual(out[3], 4)

    def test_all_series_aligned_causal_and_json_safe(self):
        specs = [{"name": name} for name in DEFAULTS]
        data = bars(list(range(80)))
        prefix = calculate_indicators(data[:60], specs)
        full = calculate_indicators(data, specs)
        for short, long in zip(prefix, full):
            for key, values in short["series"].items():
                self.assertEqual(len(long["series"][key]), len(data))
                self.assertEqual(values, long["series"][key][:60])
        json.dumps(full, allow_nan=False)

    def test_validation(self):
        for name, params in (("nope", {}), ("cci", {"period": True}), ("cci", {"period": 0}),
                             ("anchored_vwap", {"anchor": "2025-01-01"}), ("obv", {"period": 4})):
            with self.subTest(name=name, params=params), self.assertRaises(ValueError):
                calculate(name, [], **params)
