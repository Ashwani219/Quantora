"""Closed-candle chart, indicator and historical-options replay composition."""
from bisect import bisect_right
from datetime import datetime
from math import isfinite

from .mtf_candles import _Session, _frame, _timestamp, parse_source_csv, resample

MAX_SOURCE_CANDLES = 20_000
MAX_INDICATORS = 12
PRICE_CAP = 10**15


def _json_row(row):
    result = {key: value.isoformat() if isinstance(value, datetime) else value
              for key, value in row.items() if key != "close_time"}
    result["timestamp"] = row["close_time"].isoformat()
    return result


def run_advanced_charts(csv_text, settings, premium_csv=None):
    """Return completed chart rows; indicators consume real completed time bars."""
    from .chart_indicators import calculate_indicators
    from .chart_types import make_chart

    if not isinstance(csv_text, str) or not isinstance(settings, dict):
        raise ValueError("Provide underlying CSV text and a settings object.")
    if premium_csv is not None and not isinstance(premium_csv, str):
        raise ValueError("Option premiums must be CSV text.")
    if len(csv_text) + len(premium_csv or "") > 4 * 1024 * 1024:
        raise ValueError("CSV data exceeds 4 MiB.")
    cfg = {"source_timeframe": "3m", "timeframe": "3m", "session_open": "09:15",
           "session_close": "15:30", "timezone": "Asia/Kolkata", **settings}
    timeframe = _frame(cfg["timeframe"])
    chart_type = cfg.get("chart_type", "candle")
    if chart_type not in ("candle", "renko", "atr_renko", "heikin_ashi", "range"):
        raise ValueError("Choose a supported chart type.")
    enable_replay = cfg.get("renko_options", False)
    if type(enable_replay) is not bool:
        raise ValueError("Renko options replay must be on or off.")
    specs = cfg.get("indicators", [])
    if not isinstance(specs, list) or len(specs) > MAX_INDICATORS:
        raise ValueError(f"Choose at most {MAX_INDICATORS} indicators.")
    if enable_replay and (
            chart_type != "renko" or timeframe != "3m"
            or cfg["timezone"] != "Asia/Kolkata" or cfg["session_open"] != "09:15"
            or cfg["session_close"] != "15:30" or not premium_csv):
        raise ValueError(
            "NIFTY replay requires traditional Renko on 3m candles, a 09:15–15:30 "
            "Asia/Kolkata session, and historical option premiums."
        )
    source = parse_source_csv(csv_text, cfg)
    if len(source) > MAX_SOURCE_CANDLES:
        raise ValueError(f"Use at most {MAX_SOURCE_CANDLES:,} underlying candles.")
    if any(abs(row[key]) > PRICE_CAP for row in source for key in ("open", "high", "low", "close")):
        raise ValueError("Underlying OHLC value exceeds the supported price range.")
    raw_horizon = cfg.get("as_of")
    if raw_horizon is None:
        horizon = source[-1]["close_time"]
    else:
        horizon = _timestamp(raw_horizon, _Session(cfg).zone)
    if any(row.get("volume", 0) > 10**15 for row in source):
        raise ValueError("Underlying volume exceeds the supported range.")
    cfg = {**cfg, "as_of": horizon}
    frames = {}

    def get_frame(frame):
        if frame not in frames:
            frames[frame] = resample(source, frame, cfg)
        return frames[frame]

    completed = get_frame(timeframe)
    if not completed:
        raise ValueError("No completed candles at this timeframe. Check the interval and session.")
    if enable_replay:
        from .renko_options import renko_session_chart, run_renko_options

        chart = renko_session_chart(completed, cfg)
    else:
        chart = make_chart(completed, chart_type, cfg)
    if len(chart) > MAX_SOURCE_CANDLES:
        raise ValueError(f"Chart exceeds {MAX_SOURCE_CANDLES:,} bars. Increase brick size or shorten the dataset.")
    chart_closes = [row["close_time"] for row in chart]
    warnings = []
    if not chart:
        warnings.append("No completed chart bars at these settings. Increase history or adjust size.")
    overlays = []
    for spec in specs:
        if not isinstance(spec, dict) or not spec.keys() <= {"name", "params", "timeframe"}:
            raise ValueError("Each indicator needs a name, parameters, and optionally a timeframe.")
        indicator_frame = _frame(spec.get("timeframe") or timeframe)
        indicator_bars = get_frame(indicator_frame)
        close_times = [row["close_time"] for row in indicator_bars]
        indexes = [bisect_right(close_times, close) - 1 for close in chart_closes]
        indicator = calculate_indicators(
            indicator_bars, [{"name": spec.get("name"), "params": spec.get("params", {})}]
        )[0]
        series = {
            name: [values[index] if index >= 0 and values[index] is not None
                   and isfinite(values[index]) else None for index in indexes]
            for name, values in indicator["series"].items()
        }
        if not any(point is not None for values in series.values() for point in values):
            warnings.append(f"{indicator['name']} ({indicator_frame}) has no values in this view; "
                            "check warm-up, anchor, and volume data.")
        overlays.append({**indicator, "series": series, "timeframe": indicator_frame})

    strategy = None
    if enable_replay:
        strategy = run_renko_options(completed, premium_csv, cfg)
    return {"bars": [_json_row(row) for row in chart], "indicators": overlays,
            "strategy": strategy, "warnings": warnings}
