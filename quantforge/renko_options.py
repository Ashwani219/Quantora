"""Causal NIFTY option buys from closed, session-reset spot Renko bricks."""
from bisect import bisect_left
from collections import defaultdict
from datetime import time
import math

from .chart_types import make_chart
from .india import IST, _date, _source_offset, _timestamp
from .indian_options import Contract, OHLC, _candle, _number, _price, _rows, _strike

_START = time(9, 15)
_STOP = time(15, 15)


def _premiums(text, zone):
    quotes = defaultdict(dict)
    fields = ("timestamp", "symbol", "expiry", "expiry_type", "strike", "right", *OHLC)
    for number, row in _rows(text, fields, "Options"):
        if row["symbol"].upper() != "NIFTY":
            continue
        try:
            stamp = _timestamp(row["timestamp"], zone)
            expiry = _date(row["expiry"], "option expiry")
            right, kind = row["right"].upper(), row["expiry_type"].lower()
            if right not in ("CE", "PE") or kind not in ("weekly", "monthly", "both"):
                raise ValueError("Require right CE/PE and expiry_type weekly/monthly/both")
            if expiry < stamp.date():
                raise ValueError("Premium timestamp is after expiry")
            contract = Contract(expiry, _price(row["strike"], 0.000001), right)
            if contract in quotes[stamp]:
                raise ValueError("Duplicate premium timestamp and contract")
            quotes[stamp][contract] = (_candle(row, 0).open, kind)
        except (ValueError, OverflowError, OSError) as exc:
            raise ValueError(f"Options CSV line {number}: {exc}") from exc
    return quotes


def _session_bars(bars):
    sessions = defaultdict(list)
    previous = None
    for bar in bars:
        raw_open, raw_close = bar["open_time"], bar["close_time"]
        if raw_open.utcoffset() is None or raw_close.utcoffset() is None:
            raise ValueError("Underlying bars must be timezone-aware")
        opening, closing = raw_open.astimezone(IST), raw_close.astimezone(IST)
        if opening >= closing or (previous is not None and opening < previous):
            raise ValueError("Underlying bars must be timezone-aware, ordered and nonoverlapping")
        previous = closing
        if opening.date() == closing.date() and _START <= opening.time() <= _STOP:
            sessions[opening.date()].append({**bar, "open_time": opening, "close_time": closing})
    return sessions


def _session_chart(candles, settings):
    pre_stop = [bar for bar in candles if bar["close_time"].time() < _STOP]
    return make_chart(pre_stop, "renko", {"brick_size": settings.get("brick_size", 8)})


def renko_session_chart(bars, settings):
    """Return the raw reset-per-session chart used by the options replay."""
    return [brick for candles in _session_bars(bars).values()
            for brick in _session_chart(candles, settings)]


def run_renko_options(bars, premium_csv, settings):
    """Use 3-minute NIFTY underlying candles and exact option premium opens.

    Supply a complete historical weekly-expiry calendar for the backtest dates.
    No calendar date or contract price is inferred from a later premium bar.
    """
    if not isinstance(settings, dict):
        raise ValueError("Renko settings must be an object")
    dates = settings.get("weekly_expiries")
    if not isinstance(dates, list) or not dates:
        raise ValueError("Provide a complete historical weekly_expiries list")
    expiries = sorted({_date(day, "weekly expiry") for day in dates})
    quantity = _number(settings.get("lot_size", 1), "Lot size", minimum=1, integer=True)
    quantity *= _number(settings.get("lots", 1), "Lots", minimum=1, integer=True)
    if quantity > 10**12:
        raise ValueError("Total quantity cannot exceed one trillion units")
    interval = _number(settings.get("strike_interval", 50), "Strike interval", minimum=0.000001)
    enabled = {"CE": settings.get("enable_ce", True), "PE": settings.get("enable_pe", True)}
    if any(type(value) is not bool for value in enabled.values()):
        raise ValueError("enable_ce and enable_pe must be boolean")
    quotes = _premiums(premium_csv, _source_offset(settings.get("options_timezone", "IST")))
    sessions = _session_bars(bars)
    signals, fills, trades, warnings = [], [], [], []
    holding = None

    def fill(stamp, contract, side, price, reason):
        return dict(timestamp=stamp.isoformat(), right=contract.right,
                    expiry=contract.expiry.isoformat(), strike=contract.strike,
                    price=price, side=side, quantity=quantity, reason=reason)

    def finish(stamp, bar_quotes, reason):
        nonlocal holding
        _, contract, entry = holding
        quote = bar_quotes.get(contract)
        if quote is None:
            warnings.append(f"{stamp.isoformat()}: missing exact {reason} premium for held "
                            f"{contract.right} {contract.strike:g}, expiry {contract.expiry}.")
            return False
        price = quote[0]
        pnl = (price - entry["price"]) * quantity
        if not math.isfinite(pnl):
            raise ValueError("Option P&L exceeds the supported numeric range")
        fills.append(fill(stamp, contract, "sell", price, reason))
        trades.append(dict(entry_time=entry["timestamp"], exit_time=stamp.isoformat(),
                           right=contract.right, expiry=contract.expiry.isoformat(),
                           strike=contract.strike, entry_price=entry["price"],
                           exit_price=price, quantity=quantity, pnl=round(pnl, 2), reason=reason))
        holding = None
        return True

    for day, candles in sessions.items():
        if holding is not None:
            warnings.append(f"{day}: stopped after an unresolved position from {holding[0]}.")
            break
        states = {br["close_time"]: br["direction"] for br in _session_chart(candles, settings)}
        i = bisect_left(expiries, day)
        expiry = expiries[i] if i < len(expiries) else None
        pending = None
        cutoff_seen = False
        for bar in candles:
            stamp = bar["open_time"]
            bar_quotes = quotes.get(stamp, {})
            if pending is not None and stamp != pending[0]:
                warnings.append(f"{pending[0].isoformat()}: missing exact next underlying open; "
                                "Renko signal skipped.")
                pending = None
            if stamp.time() == _STOP:
                cutoff_seen = True
                if holding is not None:
                    finish(stamp, bar_quotes, "square_off")
                break
            if pending is not None:
                _, right = pending
                pending = None
                if holding is not None and holding[1].right == right:
                    pass
                elif holding is not None and not finish(stamp, bar_quotes, "reversal"):
                    pass
                elif enabled[right]:
                    if expiry is None:
                        warnings.append(f"{stamp.isoformat()}: no current weekly expiry in supplied calendar.")
                    else:
                        contract = _strike({"selection": "ATM", "right": right},
                                           expiry, bar["open"], bar_quotes, interval)
                        quote = bar_quotes.get(contract)
                        if quote is None or quote[1] not in ("weekly", "both"):
                            warnings.append(f"{stamp.isoformat()}: missing exact weekly ATM {right} "
                                            f"premium for {contract.strike:g}, expiry {expiry}.")
                        else:
                            entry = fill(stamp, contract, "buy", quote[0], "entry")
                            fills.append(entry)
                            holding = (day, contract, entry)
            closed = bar["close_time"]
            direction = states.get(closed)
            if direction in ("buy", "sell"):
                right = "CE" if direction == "buy" else "PE"
                pending = (closed, right)
                signals.append(dict(timestamp=closed.isoformat(), direction=direction, right=right))
        if pending is not None:
            warnings.append(f"{pending[0].isoformat()}: missing exact next underlying open; "
                            "Renko signal skipped.")
        if holding is not None and not cutoff_seen:
            warnings.append(f"{day}: missing exact 15:15 underlying open; square-off unresolved.")

    realized = sum(trade["pnl"] for trade in trades)
    if not math.isfinite(realized):
        raise ValueError("Total realized P&L exceeds the supported numeric range")
    unresolved = [holding[2]] if holding else []
    return dict(signals=signals, fills=fills, trades=trades, warnings=warnings,
                summary=dict(realized_pnl=round(realized, 2), trade_count=len(trades),
                             open_positions=len(unresolved), unresolved_positions=unresolved))
