"""Closed-candle voting with next-open, positional single-instrument execution."""

import math
from collections import deque
from datetime import timedelta

from .indicators import atr, ema
from .mtf_candles import _DURATIONS, _Session, _frame, _timestamp, parse_source_csv, resample


def _positive_int(value, label):
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _validate(settings):
    if not isinstance(settings, dict):
        raise ValueError("Settings must be an object")
    source = _DURATIONS[_frame(settings.get("source_timeframe", "1m"))]
    configured = settings.get("rules")
    if not isinstance(configured, list) or not configured or len(configured) > 32:
        raise ValueError("Configure 1 to 32 voting rules")
    rules = []
    seen = set()
    for rule in configured:
        if not isinstance(rule, dict):
            raise ValueError("Each voting rule must be an object")
        timeframe = _frame(rule.get("timeframe"))
        duration = _DURATIONS[timeframe]
        if duration is not None and (source is None or duration % source):
            raise ValueError("Rule timeframe must be a multiple of the source timeframe")
        indicator = rule.get("indicator", "supertrend")
        if indicator == "supertrend":
            period = _positive_int(rule.get("period", 10), "SuperTrend period")
            value = rule.get("multiplier", 3)
            if type(value) not in {int, float} or not 0 < value <= 1_000_000:
                raise ValueError("SuperTrend multiplier must be positive and finite")
            params = (period, value)
        elif indicator in ("sma", "ema"):
            if "period" in rule:
                if "fast" in rule or "slow" in rule:
                    raise ValueError("Specify either period or fast/slow, not both")
                params = (_positive_int(rule["period"], "Moving-average period"),)
            else:
                fast = _positive_int(rule.get("fast", 9), "Fast period")
                slow = _positive_int(rule.get("slow", 21), "Slow period")
                if fast >= slow:
                    raise ValueError("Fast period must be less than slow period")
                params = (fast, slow)
        else:
            raise ValueError("Indicator must be supertrend, ema, or sma")
        identity = (timeframe, indicator, params)
        if identity in seen:
            raise ValueError("Duplicate voting rules are not allowed")
        seen.add(identity)
        minutes = duration or (1440 if timeframe == "1d" else 10080)
        rules.append((timeframe, minutes, indicator, params))
    mode = settings.get("mode", "majority")
    if mode not in ("majority", "and", "or"):
        raise ValueError("Mode must be one of: majority, and, or")
    threshold = _positive_int(
        settings.get("min_confirmations", len(rules) // 2 + 1), "Minimum confirmations"
    )
    if mode == "majority" and threshold > len(rules):
        raise ValueError("Minimum confirmations cannot exceed the number of rules")
    quantity = _positive_int(settings.get("lot_size", 1), "Lot size") * _positive_int(
        settings.get("lots", 1), "Lots"
    )
    if quantity > 10**12:
        raise ValueError("Total quantity cannot exceed one trillion units")
    return rules, mode, threshold, quantity


def _supertrend(bars, period, multiplier):
    # ATR with Wilder's smoothing; its first true range is high minus low.
    from types import SimpleNamespace

    ranges = atr([SimpleNamespace(**bar) for bar in bars], period)
    lower = upper = None
    direction = -1
    states = []
    for index, (bar, width) in enumerate(zip(bars, ranges)):
        if width is None:
            states.append(0)
            continue
        mid = bar["low"] + (bar["high"] - bar["low"]) / 2
        raw_lower = mid - multiplier * width
        raw_upper = mid + multiplier * width
        if lower is None:
            lower, upper = raw_lower, raw_upper
        else:
            previous = bars[index - 1]["close"]
            lower = raw_lower if raw_lower > lower or previous < lower else lower
            upper = raw_upper if raw_upper < upper or previous > upper else upper
            if direction == -1 and bar["close"] > upper:
                direction = 1
            elif direction == 1 and bar["close"] < lower:
                direction = -1
        states.append(direction)
    return states


def _average(prices, period, indicator):
    if indicator == "ema":
        return [value if i + 1 >= period else None for i, value in enumerate(ema(prices, period))]
    result, window, running = [], deque(), 0
    for price in prices:
        window.append(price)
        running += price
        if len(window) > period:
            running -= window.popleft()
        result.append(running / period if len(window) == period else None)
    return result


def _states(bars, indicator, params):
    if indicator == "supertrend":
        return _supertrend(bars, *params)
    prices = [bar["close"] for bar in bars]
    if len(params) == 1:
        fast = prices
    else:
        fast = _average(prices, params[0], indicator)
    slow = _average(prices, params[-1], indicator)
    return [
        0 if a is None or b is None else int(a > b) - int(a < b)
        for a, b in zip(fast, slow)
    ]


def _direction(value):
    return {1: "long", 0: "neutral", -1: "short"}[value]


def _vote(buy, sell, mode, threshold, count):
    if mode == "and":
        return int(buy == count) - int(sell == count)
    if mode == "or":
        return int(buy > 0 and not sell) - int(sell > 0 and not buy)
    if buy >= threshold > sell:
        return 1
    if sell >= threshold > buy:
        return -1
    return 0


def _expires_at(candle, timeframe, minutes, session):
    """Expire when the next scheduled same-timeframe close is due."""
    day, _, stop = session.locate(candle["open_time"])
    if timeframe == "1w":
        monday = day - timedelta(days=day.weekday())
        return session.bounds(monday + timedelta(days=7 + max(session.days)))[1]
    close = candle["close_time"]
    if timeframe != "1d" and close < stop:
        return min(_timestamp(close, session.zone) + timedelta(minutes=minutes), stop)
    day += timedelta(days=1)
    while day.weekday() not in session.days:
        day += timedelta(days=1)
    start, stop = session.bounds(day)
    return stop if timeframe == "1d" else min(start + timedelta(minutes=minutes), stop)


def run_multi_timeframe(csv_text, settings):
    """Calculate only from closed bars and leave any final position open."""
    rules, mode, threshold, quantity = _validate(settings)
    if not isinstance(csv_text, str) or len(csv_text) > 20_000_000:
        raise ValueError("Source CSV must be text of at most 20 million characters")
    source = parse_source_csv(csv_text, settings)
    if len(source) > 100_000:
        raise ValueError("Source CSV cannot exceed 100,000 candles")
    session = _Session(settings)
    horizon = settings.get("as_of")
    if horizon is None:
        horizon = source[-1]["close_time"]
    else:
        horizon = _timestamp(horizon, session.zone)
        source = [bar for bar in source if bar["close_time"] <= horizon]
        if not source:
            raise ValueError("No completed source candles at as_of")
    if any(abs(bar[key]) > 10**15 for bar in source for key in ("open", "high", "low", "close")):
        raise ValueError("Source price exceeds the supported magnitude (10^15)")
    settings = {**settings, "as_of": horizon}
    bars_by_minutes = {}
    streams, warnings = [], []
    for timeframe, minutes, indicator, params in rules:
        if minutes not in bars_by_minutes:
            bars = resample(source, timeframe, settings)
            expires = [_expires_at(bar, timeframe, minutes, session) for bar in bars]
            bars_by_minutes[minutes] = (bars, expires)
        bars, expires = bars_by_minutes[minutes]
        states = _states(bars, indicator, params)
        if len(bars) < (params[-1] if indicator != "supertrend" else params[0]):
            warnings.append(f"{timeframe} {indicator}: insufficient completed candles for warm-up.")
        streams.append((bars, states, expires))

    positions = [-1] * len(rules)
    chart, signals, fills, trades, equity = [], [], [], [], []
    pending = position = 0
    entry_time = None
    entry_price = realized = unrealized = peak = drawdown = 0.0
    previous_close = None
    for bar in source:
        if pending and previous_close is not None and bar["open_time"] > previous_close:
            current_votes = [
                states[j] if j >= 0 and bar["open_time"] < expires[j] else 0
                for j, (_, states, expires) in zip(positions, streams)
            ]
            surviving = _vote(current_votes.count(1), current_votes.count(-1),
                              mode, threshold, len(rules))
            if surviving != pending:
                pending = 0
        previous_close = bar["close_time"]
        open_time = bar["open_time"].isoformat()
        close_time = bar["close_time"].isoformat()
        if pending and pending != position:
            side = "buy" if pending == 1 else "sell"
            price = bar["open"]
            if position:
                pnl = (price - entry_price) * quantity * position
                realized += pnl
                fills.append(dict(timestamp=open_time, side=side, price=price,
                                  quantity=quantity, reason="reversal_exit"))
                trades.append(dict(entry_time=entry_time, exit_time=open_time,
                                   direction=_direction(position), entry_price=entry_price,
                                   exit_price=price, quantity=quantity, pnl=pnl))
            fills.append(dict(timestamp=open_time, side=side, price=price,
                              quantity=quantity, reason="entry" if not position else "reversal_entry"))
            position, entry_time, entry_price = pending, open_time, price

        votes = []
        for i, ((timeframe, _, indicator, _), (bars, states, expires)) in enumerate(zip(rules, streams)):
            j = positions[i]
            while j + 1 < len(bars) and bars[j + 1]["close_time"] <= bar["close_time"]:
                j += 1
            positions[i] = j
            vote = 0
            if j >= 0 and bar["close_time"] < expires[j]:
                vote = states[j]
            votes.append(dict(timeframe=timeframe, indicator=indicator, direction=_direction(vote)))
        buy = sum(vote["direction"] == "long" for vote in votes)
        sell = sum(vote["direction"] == "short" for vote in votes)
        pending = _vote(buy, sell, mode, threshold, len(rules))
        signals.append(dict(timestamp=close_time, direction=_direction(pending),
                            buy_votes=buy, sell_votes=sell, votes=votes))
        chart.append(dict(timestamp=close_time, open_time=open_time,
                          **{key: bar[key] for key in ("open", "high", "low", "close")}))
        unrealized = (bar["close"] - entry_price) * quantity * position
        total = realized + unrealized
        if not math.isfinite(total):
            raise ValueError("P&L exceeds the supported numeric range")
        peak = max(peak, total)
        drawdown = max(drawdown, peak - total)
        equity.append(dict(timestamp=close_time, equity=total, gross_pnl=total))

    if pending and pending != position:
        warnings.append("Final signal has no next source candle open; no order was filled.")
    summary = dict(realized_pnl=realized, unrealized_pnl=unrealized, total_pnl=realized + unrealized,
                   trade_count=len(trades), position=_direction(position), max_drawdown=drawdown)
    return dict(bars=chart, signals=signals, fills=fills, trades=trades,
                equity=equity, summary=summary, warnings=warnings)
