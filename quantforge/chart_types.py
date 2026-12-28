"""Causal chart transforms; synthetic prices are not execution prices."""

from collections import deque
from datetime import datetime
from decimal import Decimal, InvalidOperation
from math import isfinite

_CHARTS = {"candle", "heikin_ashi", "renko", "atr_renko", "range"}
_MAX_PER_SOURCE = 10_000
_MAX_TOTAL = 200_000


def _number(value, name, *, positive=False):
    try:
        result = Decimal(str(value))
        valid = result.is_finite() and isfinite(float(result))
    except (ValueError, TypeError, OverflowError, InvalidOperation):
        valid = False
    if not valid or (positive and (result <= 0 or float(result) <= 0)):
        raise ValueError(f"{name} must be a {'positive ' if positive else ''}finite number")
    return result


def _direction(open_, close):
    return "buy" if close > open_ else "sell" if close < open_ else "neutral"


def _validate(bar, previous):
    start, end = bar.get("open_time"), bar.get("close_time")
    if not all(isinstance(t, datetime) and t.utcoffset() is not None for t in (start, end)):
        raise ValueError("Bar times must be timezone-aware datetime values")
    if end <= start or (previous is not None and start < previous):
        raise ValueError("Bars must be ordered and nonoverlapping with positive duration")
    prices = tuple(_number(bar.get(k), k) for k in ("open", "high", "low", "close"))
    o, h, low, c = prices
    if not low <= min(o, c) <= max(o, c) <= h:
        raise ValueError("Invalid bar OHLC")
    return prices


def _bar(source, open_, high, low, close, *, size=None):
    row = dict(
        open_time=source["open_time"], close_time=source["close_time"],
        open=float(open_), high=float(high), low=float(low), close=float(close),
        direction=_direction(open_, close),
    )
    if size is None:
        if "volume" in source:
            row["volume"] = source["volume"]
    else:
        row["brick_size"] = float(size)
    return row


def make_chart(bars, chart_type, settings=None):
    """Build bars from chronologically ordered, completed source bars only.

    Renko uses the first completed close as its unprinted anchor and reverses
    after two current brick widths. ATR Renko uses the simple average of the
    prior `atr_period` true ranges (first TR is high minus low), locks that size
    for each source bar, and anchors at the final warm-up close. A zero prior
    ATR emits no brick. Range bars use one width for either direction.
    Brick timestamps identify the confirming source bar; brick volume is omitted.
    """
    if chart_type not in _CHARTS:
        raise ValueError(f"Unsupported chart type: {chart_type}")
    if settings is None:
        settings = {}
    if not hasattr(settings, "get"):
        raise ValueError("Chart settings must be a mapping")
    size = None
    if chart_type in {"renko", "range"}:
        key = "brick_size" if chart_type == "renko" else "range_size"
        size = _number(settings.get(key, 8), key, positive=True)
    period = 14
    multiplier = Decimal(1)
    if chart_type == "atr_renko":
        period = settings.get("atr_period", 14)
        if isinstance(period, bool) or not isinstance(period, int) or not 1 <= period <= 100_000:
            raise ValueError("atr_period must be an integer from 1 to 100000")
        multiplier = _number(settings.get("atr_multiplier", 1), "atr_multiplier", positive=True)
    history = deque()
    tr_sum = Decimal(0)
    output = []
    previous_time = prior_close = ha_open = ha_close = anchor = None
    trend = 0
    for source in bars:
        o, h, low, c = _validate(source, previous_time)
        previous_time = source["close_time"]
        if chart_type == "candle":
            output.append(_bar(source, o, h, low, c))
            continue
        if chart_type == "heikin_ashi":
            ha_open = (o + c) / 2 if ha_open is None else (ha_open + ha_close) / 2
            ha_close = (o + h + low + c) / 4
            output.append(_bar(source, ha_open, max(h, ha_open, ha_close), min(low, ha_open, ha_close), ha_close))
            continue
        if chart_type == "atr_renko":
            size = tr_sum * multiplier / period if len(history) == period else None
            tr = h - low if prior_close is None else max(h - low, abs(h - prior_close), abs(low - prior_close))
            prior_close = c
            history.append(tr)
            tr_sum += tr
            if len(history) > period:
                tr_sum -= history.popleft()
            if size is None:
                anchor = c
                continue
            if not size:
                continue
            _number(size, "ATR brick size", positive=True)
        if anchor is None:
            anchor = c
            continue
        delta = c - anchor
        sign = 1 if delta >= 0 else -1
        reversal = chart_type != "range" and trend == -sign
        distance = abs(delta)
        skipped = int(reversal)
        if distance < size * (1 + skipped):
            continue
        if distance >= size * (_MAX_PER_SOURCE + skipped + 1):
            raise ValueError("Too many chart bricks for a single source bar")
        count = int(distance // size) - skipped
        if len(output) + count > _MAX_TOTAL:
            raise ValueError("Too many chart bricks")
        step = size * sign
        for _ in range(count):
            brick_open = anchor + step * skipped
            brick_close = brick_open + step
            if float(brick_open) == float(brick_close):
                raise ValueError("Brick size is too small to represent at this price")
            output.append(_bar(source, brick_open, max(brick_open, brick_close), min(brick_open, brick_close), brick_close, size=size))
            anchor = brick_close
            skipped = 0
        trend = sign
    return output
