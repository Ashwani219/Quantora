"""Causal overlays and oscillators aligned to completed OHLC bars.

Inputs are chronological bars. No formula imputes volume or uses a later
bar to populate an earlier value. None denotes an unavailable value.
"""
from datetime import datetime
from math import isfinite, isqrt

DEFAULTS = {
    "chandelier": dict(period=22, multiplier=3),
    "anchored_vwap": dict(anchor=None),
    "pivots": dict(period="candle"),
    "ichimoku": dict(conversion=9, base=26, span_b=52, displacement=26),
    "keltner": dict(period=20, atr_period=10, multiplier=2),
    "williams_r": dict(period=14),
    "cci": dict(period=20),
    "mfi": dict(period=14),
    "obv": {},
    "hma": dict(period=20),
    "dema": dict(period=20),
    "tema": dict(period=20),
}


def _parameters(name, params):
    if not isinstance(params, dict):
        raise ValueError(f"{name} params must be an object")
    unknown = params.keys() - DEFAULTS[name].keys()
    if unknown:
        raise ValueError(f"Unknown {name} parameter: {sorted(unknown)[0]}")
    out = DEFAULTS[name] | params
    for key, value in out.items():
        if key == "anchor":
            if value is not None:
                try:
                    value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    if value.tzinfo is None:
                        raise ValueError
                except (AttributeError, ValueError) as exc:
                    raise ValueError("anchor must be an ISO timestamp with an explicit timezone") from exc
                out[key] = value
        elif name == "pivots":
            if value not in ("candle", "session"):
                raise ValueError("Pivot period must be candle or session")
        elif key == "multiplier":
            if type(value) not in (int, float) or not 0 < value <= 100:
                raise ValueError("multiplier must be a number above 0 and at most 100")
        elif type(value) is not int or not (0 if key == "displacement" else 1) <= value <= 1000:
            raise ValueError(f"{key} must be an integer between {'0' if key == 'displacement' else '1'} and 1000")
    return out


def _smooth(values, period, alpha):
    """Seed a recursively weighted average only after a full observed window."""
    out, seed, prior = [], [], None
    for value in values:
        if value is None:
            seed, prior = [], None
        elif prior is not None:
            prior = (1 - alpha) * prior + alpha * value
        else:
            seed.append(value)
            if len(seed) == period:
                prior = sum(value / period for value in seed)
        out.append(prior)
    return out


def _ema(values, period):
    return _smooth(values, period, 2 / (period + 1))


def _extrema(bars, period, op, field):
    return [None] * min(period - 1, len(bars)) + [
        op(bar[field] for bar in bars[i - period + 1:i + 1])
        for i in range(period - 1, len(bars))
    ]


def _atr(bars, period):
    values, prior = [], None
    for bar in bars:
        high, low = bar["high"], bar["low"]
        values.append(high - low if prior is None else max(high - low, abs(high - prior), abs(low - prior)))
        prior = bar["close"]
    return _smooth(values, period, 1 / period)


def _typical(bars):
    return [bar["high"] / 3 + bar["low"] / 3 + bar["close"] / 3 for bar in bars]


def _volume(bar):
    value = bar.get("volume")
    if value is None:
        return None
    if type(value) not in (int, float) or not isfinite(value) or value < 0:
        raise ValueError("Volume must be finite and nonnegative")
    return value


def _chandelier(bars, period, multiplier):
    atr = _atr(bars, period)
    high = _extrema(bars, period, max, "high")
    low = _extrema(bars, period, min, "low")
    return {
        "long": [h - multiplier * a if a is not None else None for h, a in zip(high, atr)],
        "short": [l + multiplier * a if a is not None else None for l, a in zip(low, atr)],
    }


def _anchored_vwap(bars, anchor):
    out, total, size, unavailable = [], 0.0, 0.0, False
    for bar, price in zip(bars, _typical(bars)):
        if anchor is not None and bar["open_time"] < anchor:
            out.append(None)
            continue
        volume = _volume(bar)
        if volume is None:
            unavailable = True
        if not unavailable:
            total += price * volume
            size += volume
        out.append(total / size if size and not unavailable else None)
    return {"value": out}


def _pivots(bars, period):
    out = {name: [] for name in ("pivot", "r1", "r2", "r3", "s1", "s2", "s3")}
    previous = active = day = None
    for bar in bars:
        high, low, close = bar["high"], bar["low"], bar["close"]
        if period == "session":
            current = bar["open_time"].date()
            if current != day:
                previous, active, day = active, None, current
        if previous is None:
            levels = [None] * len(out)
        else:
            h, l, c = previous
            p = h / 3 + l / 3 + c / 3
            levels = (p, 2 * p - l, p + h - l, h + 2 * (p - l), 2 * p - h, p - (h - l), l - 2 * (h - p))
        for series, value in zip(out.values(), levels):
            series.append(value)
        if period == "candle":
            previous = high, low, close
        elif active is None:
            active = high, low, close
        else:
            active = max(active[0], high), min(active[1], low), close
    return out


def _ichimoku(bars, conversion, base, span_b, displacement):
    def midpoint(period):
        high = _extrema(bars, period, max, "high")
        low = _extrema(bars, period, min, "low")
        return [None if h is None else h / 2 + l / 2 for h, l in zip(high, low)]

    def lead(values):
        # Publish only at the plotted index. Never backfill from a future close.
        return [None] * min(displacement, len(bars)) + values[:len(bars) - displacement] if displacement < len(bars) else [None] * len(bars)

    conv, baseline = midpoint(conversion), midpoint(base)
    a = [None if x is None or y is None else x / 2 + y / 2 for x, y in zip(conv, baseline)]
    return {"conversion": conv, "base": baseline, "span_a": lead(a), "span_b": lead(midpoint(span_b))}


def _keltner(bars, period, atr_period, multiplier):
    mid = _ema([bar["close"] for bar in bars], period)
    atr = _atr(bars, atr_period)
    return {
        "middle": mid,
        "upper": [m + multiplier * a if m is not None and a is not None else None for m, a in zip(mid, atr)],
        "lower": [m - multiplier * a if m is not None and a is not None else None for m, a in zip(mid, atr)],
    }


def _williams_r(bars, period):
    high = _extrema(bars, period, max, "high")
    low = _extrema(bars, period, min, "low")
    return {"value": [
        -100 * ((h - bar["close"]) / (h - l)) if h is not None and h != l else None
        for bar, h, l in zip(bars, high, low)
    ]}


def _cci(bars, period):
    typical, out = _typical(bars), [None] * min(period - 1, len(bars))
    for i in range(period - 1, len(bars)):
        window = typical[i - period + 1:i + 1]
        mean = sum(value / period for value in window)
        deviation = sum(abs(value - mean) / period for value in window)
        out.append((typical[i] - mean) / (0.015 * deviation) if deviation and min(window) != max(window) else None)
    return {"value": out}


def _mfi(bars, period):
    typical, flows = _typical(bars), []
    for i, (price, bar) in enumerate(zip(typical, bars)):
        vol = _volume(bar)
        if not i or vol is None:
            flows.append(None)
        elif price > typical[i - 1]:
            flows.append((price * vol, 0))
        elif price < typical[i - 1]:
            flows.append((0, price * vol))
        else:
            flows.append((0, 0))
    values = [None] * min(period, len(bars))
    for i in range(period, len(bars)):
        window = flows[i - period + 1:i + 1]
        if any(flow is None for flow in window):
            values.append(None)
        else:
            pos, neg = (sum(flow[side] for flow in window) for side in (0, 1))
            values.append(100 * (pos / (pos + neg)) if pos + neg else None)
    return {"value": values}


def _obv(bars):
    out, total, previous = [], 0, None
    for bar in bars:
        close, vol = bar["close"], _volume(bar)
        if previous is not None and close != previous and total is not None:
            total = None if vol is None else total + (vol if close > previous else -vol)
        out.append(total if vol is not None else None)
        previous = close
    return {"value": out}


def _wma(values, period):
    out = [None] * min(period - 1, len(values))
    denom = period * (period + 1) / 2
    for i in range(period - 1, len(values)):
        window = values[i - period + 1:i + 1]
        out.append(None if any(v is None for v in window) else sum((j / denom) * v for j, v in enumerate(window, 1)))
    return out


def _hma(bars, period):
    values = [bar["close"] for bar in bars]
    short, long = _wma(values, max(1, period // 2)), _wma(values, period)
    return {"value": _wma([None if y is None else 2 * x - y for x, y in zip(short, long)], isqrt(period))}


def _dema(bars, period):
    first = _ema([bar["close"] for bar in bars], period)
    second = _ema(first, period)
    return {"value": [None if b is None else 2 * a - b for a, b in zip(first, second)]}


def _tema(bars, period):
    first = _ema([bar["close"] for bar in bars], period)
    second = _ema(first, period)
    third = _ema(second, period)
    return {"value": [None if c is None else 3 * a - 3 * b + c for a, b, c in zip(first, second, third)]}


_CALCULATE = {
    "chandelier": _chandelier, "anchored_vwap": _anchored_vwap, "pivots": _pivots,
    "ichimoku": _ichimoku, "keltner": _keltner, "williams_r": _williams_r, "cci": _cci,
    "mfi": _mfi, "obv": _obv, "hma": _hma, "dema": _dema, "tema": _tema,
}


def calculate_indicators(bars, specs):
    """Return selected indicator series with finite numbers or JSON-null values."""
    if not isinstance(specs, list) or len(specs) > len(DEFAULTS):
        raise ValueError(f"indicators must be a list of at most {len(DEFAULTS)} specifications")
    result = []
    for spec in specs:
        if not isinstance(spec, dict):
            raise ValueError("Indicator specifications must be objects")
        name = spec.get("name")
        if not isinstance(name, str) or name not in _CALCULATE:
            raise ValueError(f"Unknown chart indicator: {name!r}")
        if any(entry["name"] == name for entry in result):
            raise ValueError(f"Duplicate chart indicator: {name}")
        series = _CALCULATE[name](bars, **_parameters(name, spec.get("params", {})))
        result.append({"name": name, "series": {
            label: [value if value is not None and isfinite(value) else None for value in values]
            for label, values in series.items()
        }})
    return result
