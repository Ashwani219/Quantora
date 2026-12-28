import unittest

from quantforge.mtf_candles import parse_source_csv, resample


def source(stamps, settings):
    return parse_source_csv(
        "timestamp,open,high,low,close,volume\n" + "".join(
            f"{stamp},{i + 10},{i + 12},{i + 9},{i + 11},2\n"
            for i, stamp in enumerate(stamps)
        ),
        settings,
    )


class CandleTests(unittest.TestCase):
    def test_no_gap_fill_and_no_unknown_final_close(self):
        settings = {"session_close": "09:06"}
        stamps = [f"2026-01-05T09:0{i}" for i in (0, 1, 2, 4, 5)]
        rows = source(stamps, settings)
        out = resample(rows, "2m", settings)
        self.assertEqual(len(out), 1)
        self.assertEqual(
            tuple(out[0][key] for key in ("open", "high", "low", "close", "volume")),
            (10, 13, 9, 12, 4),
        )
        self.assertEqual(len(resample(rows, "2m", dict(settings, as_of="2026-01-05T09:06"))), 2)
        self.assertEqual(resample(rows, "daily", dict(settings, as_of="2026-01-05T09:06")), [])

    def test_short_session_end_is_complete_if_observed(self):
        settings = {"session_close": "09:03", "as_of": "2026-01-05T09:03"}
        rows = source([f"2026-01-05T09:0{i}" for i in range(3)], settings)
        result = resample(rows, "2m", settings)
        self.assertEqual([c["close_time"].minute for c in result], [2, 3])

    def test_week_uses_configured_sessions_and_actual_final_close(self):
        settings = {"session_close": "09:02"}
        stamps = [f"2026-01-{day:02}T09:0{minute}" for day in range(5, 10) for minute in range(2)]
        rows = source(stamps, settings)
        self.assertEqual(resample(rows, "weekly", settings), [])
        complete = dict(settings, as_of="2026-01-09T09:02")
        weekly = resample(rows, "weekly", complete)
        self.assertEqual(len(weekly), 1)
        self.assertEqual(weekly[0]["close_time"].weekday(), 4)
        self.assertEqual(resample(rows[:2] + rows[4:], "weekly", complete), [])

    def test_overnight_session_uses_start_weekday(self):
        settings = {"session_open": "23:59", "session_close": "00:01", "session_weekdays": [4]}
        rows = source(["2026-01-09T23:59", "2026-01-10T00:00"], settings)
        out = resample(rows, "daily", dict(settings, as_of="2026-01-10T00:01"))
        self.assertEqual((out[0]["open_time"].weekday(), out[0]["close_time"].weekday()), (4, 5))

    def test_validation(self):
        duplicate = ["2026-01-05T09:00"] * 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            source(duplicate, {})
        with self.assertRaisesRegex(ValueError, "Invalid OHLC"):
            parse_source_csv("timestamp,open,high,low,close\n2026-01-05T09:00,nan,2,0,1\n", {})
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            source(["2026-11-01T01:30"], {"timezone": "America/New_York"})
        with self.assertRaisesRegex(ValueError, "exact multiple"):
            resample([], "5m", {"source_timeframe": "2m"})

    def test_daily_date_only_and_windows_zone_fallback(self):
        from unittest.mock import patch
        from zoneinfo import ZoneInfoNotFoundError

        settings = {"source_timeframe": "daily", "as_of": "2026-01-05T23:30"}
        csv = "date,open,high,low,close\n2026-01-05,10,12,9,11\n"
        with patch("quantforge.mtf_candles.ZoneInfo", side_effect=ZoneInfoNotFoundError):
            rows = parse_source_csv(csv, settings)
            self.assertTrue(rows[0]["open_time"].isoformat().endswith("09:00:00+05:30"))
            self.assertEqual(len(resample(rows, "1d", settings)), 1)
