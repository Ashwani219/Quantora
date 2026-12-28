"""Intraday Indian options simulation with exact joins and causal OHLC execution.

Bar timestamps label opens in IST after normalization. Decisions from closes
become orders on later bars. Fills never use a carried-forward premium.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
import csv
import io
import math

from .india import INSTRUMENTS, IST, _clock, _date, _source_offset, _timestamp


DEFAULT_INTERVALS = {"NIFTY": 50, "BANKNIFTY": 100, "FINNIFTY": 50, "MIDCPNIFTY": 25}
EXPIRIES = {
    "current_weekly": ("weekly", 0), "next_weekly": ("weekly", 1),
    "current_monthly": ("monthly", 0), "next_monthly": ("monthly", 1),
}
TRADE_FIELDS = (
    "cycle", "leg", "symbol", "expiry", "strike", "right", "side", "quantity",
    "lots", "entry_time", "exit_time", "entry_price", "exit_price", "pnl", "reason",
)


def _leg(right, side, selection="ATM", steps=0):
    return {"right": right, "side": side, "selection": selection, "steps": steps,
            "quantity": 1}


TEMPLATES = {
    "long_straddle": [_leg("CE", "buy"), _leg("PE", "buy")],
    "short_straddle": [_leg("CE", "sell"), _leg("PE", "sell")],
    "long_strangle": [_leg("CE", "buy", "OTM", 1), _leg("PE", "buy", "OTM", 1)],
    "short_strangle": [_leg("CE", "sell", "OTM", 1), _leg("PE", "sell", "OTM", 1)],
    "iron_condor": [
        _leg("CE", "sell", "OTM", 1), _leg("PE", "sell", "OTM", 1),
        _leg("CE", "buy", "OTM", 2), _leg("PE", "buy", "OTM", 2),
    ],
    "iron_butterfly": [
        _leg("CE", "sell"), _leg("PE", "sell"),
        _leg("CE", "buy", "OTM", 1), _leg("PE", "buy", "OTM", 1),
    ],
    "bull_call_spread": [_leg("CE", "buy"), _leg("CE", "sell", "OTM", 1)],
    "bear_put_spread": [_leg("PE", "buy"), _leg("PE", "sell", "OTM", 1)],
}


def _number(value, label, *, minimum=0, integer=False):
    if type(value) not in (int, float) or not minimum <= value <= 1e9:
        raise ValueError(f"Invalid {label}")
    if integer and int(value) != value:
        raise ValueError(f"{label} must be a whole number")
    return int(value) if integer else value


def _optional(mapping, name, minimum=0.000001, integer=False):
    value = mapping.get(name)
    return None if value is None else _number(value, name, minimum=minimum, integer=integer)


def _config(raw):
    if not isinstance(raw, dict):
        raise ValueError("Options settings must be an object")
    symbol = raw.get("symbol", "NIFTY")
    if symbol not in INSTRUMENTS["NSE"]:
        raise ValueError("Select NIFTY, BANKNIFTY, FINNIFTY or MIDCPNIFTY")
    ref = raw.get("reference", "spot")
    if ref not in ("spot", "futures"):
        raise ValueError("Reference must be spot or futures")
    template = raw.get("template", "short_straddle")
    if not isinstance(template, str) or template not in (*TEMPLATES, "custom"):
        raise ValueError("Unknown options strategy template")
    legs = raw.get("legs")
    if legs is None:
        legs = TEMPLATES.get(template)
    if not isinstance(legs, list) or not 1 <= len(legs) <= 16:
        raise ValueError("Provide between 1 and 16 legs")
    normalized = []
    for leg in legs:
        if not isinstance(leg, dict):
            raise ValueError("Every leg must be an object")
        right, side, selection = leg.get("right"), leg.get("side"), leg.get("selection", "ATM")
        if right not in ("CE", "PE") or side not in ("buy", "sell"):
            raise ValueError("Each leg needs right CE/PE and side buy/sell")
        if selection not in ("ATM", "ITM", "OTM", "PREMIUM", "FIXED"):
            raise ValueError("Unknown strike selection")
        explicit = "strike" if selection == "FIXED" else "premium" if selection == "PREMIUM" else None
        if explicit and leg.get(explicit) is None:
            raise ValueError(f"{selection} requires a {explicit}")
        normalized.append({
            "right": right, "side": side, "selection": selection,
            "steps": _number(leg.get("steps", 1 if selection in ("ITM", "OTM") else 0),
                             "strike steps", minimum=int(selection in ("ITM", "OTM")), integer=True),
            "quantity": _number(leg.get("quantity", 1), "lots", minimum=1, integer=True),
            **{k: _optional(leg, k) for k in ("strike", "premium", "stop", "target")},
        })
    begin, end = _clock(raw.get("entry", "09:30")), _clock(raw.get("exit", "15:20"))
    if not _clock("09:15") <= begin < end <= _clock("15:30"):
        raise ValueError("Require 09:15 ≤ entry < exit ≤ 15:30 IST")
    mode = raw.get("expiry_mode", "current_weekly")
    if not isinstance(mode, str) or mode not in (*EXPIRIES, "custom"):
        raise ValueError("Unknown expiry mode")
    lo, hi = (_optional(raw, x, minimum=0, integer=True) for x in ("min_dte", "max_dte"))
    if lo is not None and hi is not None and lo > hi:
        raise ValueError("Minimum DTE cannot exceed maximum DTE")
    return dict(
        symbol=symbol, reference=ref, legs=normalized, entry=begin, exit=end,
        expiry_mode=mode, expiry=_date(raw.get("expiry"), "custom expiry") if mode == "custom" else None,
        interval=_number(raw.get("interval", DEFAULT_INTERVALS[symbol]), "strike interval", minimum=1, integer=True),
        lot_size=_number(raw.get("lot_size", 1), "units per lot", minimum=1, integer=True),
        min_dte=lo, max_dte=hi,
        max_reentries=_optional(raw, "max_reentries", minimum=0, integer=True),
        underlying_timezone=_source_offset(raw.get("underlying_timezone", "IST")),
        options_timezone=_source_offset(raw.get("options_timezone", "IST")),
        **{k: _optional(raw, k) for k in ("offset_points", "premium_stop", "premium_target",
                                          "profit_limit", "loss_limit", "trailing_stop", "breakeven")},
    )


@dataclass(frozen=True)
class Candle:
    open: float
    close: float


@dataclass(frozen=True, order=True)
class Contract:
    expiry: date
    strike: float
    right: str


def _rows(text, fields, label):
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"{label} CSV is required")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if reader.fieldnames is None:
        raise ValueError(f"{label} CSV needs a header")
    reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]
    if len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError(f"{label} CSV has duplicate headers")
    missing = set(fields) - set(reader.fieldnames)
    if missing:
        raise ValueError(f"{label} CSV missing: {', '.join(sorted(missing))}")
    for row_number, row in enumerate(reader, 1):
        if row_number > 200_000:
            raise ValueError(f"{label} CSV exceeds 200,000 rows; split the date range")
        if None in row or any(row.get(k) is None for k in fields):
            raise ValueError(f"{label} CSV line {reader.line_num}: malformed row")
        yield reader.line_num, {k: row[k].strip() for k in fields}


def _price(text, minimum=0):
    try:
        return _number(float(text), "CSV price", minimum=minimum)
    except ValueError:
        raise ValueError("Prices must be finite, nonnegative numbers") from None


def _candle(row, minimum):
    o, h, l, c = (_price(row[k], minimum) for k in ("open", "high", "low", "close"))
    if l > min(o, c) or h < max(o, c):
        raise ValueError("High/low must contain the open and close")
    return Candle(o, c)


OHLC = ("open", "high", "low", "close")


def _load(underlying, options, cfg):
    ref, quotes, listings = {}, defaultdict(dict), {}
    for n, row in _rows(underlying, ("timestamp", "symbol", "reference", *OHLC), "Underlying"):
        if row["symbol"].upper() != cfg["symbol"] or row["reference"].lower() != cfg["reference"]:
            continue
        try:
            ts = _timestamp(row["timestamp"], cfg["underlying_timezone"])
            if ts in ref:
                raise ValueError("Duplicate reference timestamp after normalization")
            ref[ts] = _candle(row, 0.000001)
        except (ValueError, OverflowError, OSError) as err:
            raise ValueError(f"Underlying CSV line {n}: {err}") from None
    expiries = {}
    for n, row in _rows(options, ("timestamp", "symbol", "expiry", "expiry_type", "strike", "right", *OHLC),
                        "Options"):
        if row["symbol"].upper() != cfg["symbol"]:
            continue
        try:
            ts = _timestamp(row["timestamp"], cfg["options_timezone"])
            kind, right = row["expiry_type"].lower(), row["right"].upper()
            if kind not in ("weekly", "monthly", "both") or right not in ("CE", "PE"):
                raise ValueError("Require expiry_type weekly/monthly/both and right CE/PE")
            expiry = _date(row["expiry"], "contract expiry")
            if expiry < ts.date():
                raise ValueError("Premium timestamp is after contract expiry")
            contract = Contract(expiry, _price(row["strike"], 0.000001), right)
            if contract in quotes[ts]:
                raise ValueError("Duplicate premium timestamp and contract")
            quotes[ts][contract] = _candle(row, 0)
            types = ("weekly", "monthly") if kind == "both" else (kind,)
            for typ in types:
                key = (expiry, typ)
                expiries[key] = min(expiries.get(key, ts), ts)
            listings[expiry] = min(listings.get(expiry, ts), ts)
        except (ValueError, OverflowError, OSError) as err:
            raise ValueError(f"Options CSV line {n}: {err}") from None
    if not ref:
        raise ValueError("No underlying bars for the selected symbol and reference")
    if not quotes:
        raise ValueError("No premium rows for the selected symbol")
    return ref, quotes, listings, expiries


def _expiry(ts, cfg, listings, expiries):
    mode = cfg["expiry_mode"]
    if mode == "custom":
        selected = cfg["expiry"]
        if selected not in listings or listings[selected] > ts or selected < ts.date():
            return None
    else:
        kind, index = EXPIRIES[mode]
        dated = sorted(e for (e, t), seen in expiries.items()
                       if t == kind and seen <= ts and e >= ts.date())
        if len(dated) <= index:
            return None
        selected = dated[index]
    dte = (selected - ts.date()).days
    if ((cfg["min_dte"] is not None and dte < cfg["min_dte"])
            or (cfg["max_dte"] is not None and dte > cfg["max_dte"])):
        return None
    return selected


def _strike(leg, expiry, witness, bar, interval):
    kind = leg["selection"]
    atm = math.floor(witness / interval + 0.5) * interval
    right = leg["right"]
    if kind == "PREMIUM":
        candidates = [c for c in bar if c.expiry == expiry and c.right == right]
        return min(candidates, default=None, key=lambda c: (
            abs(bar[c].open - leg["premium"]), abs(c.strike - atm), c.strike))
    strike = atm
    if kind == "FIXED":
        strike = leg["strike"]
    elif kind in ("ITM", "OTM"):
        direction = 1 if (right == "CE") == (kind == "OTM") else -1
        strike += direction * interval * leg["steps"]
    return Contract(expiry, strike, right)


def _cash(value):
    return round(value, 2)


def _stamp(ts):
    return ts.isoformat()


@dataclass
class Position:
    leg: int
    contract: Contract
    spec: dict
    units: int
    price: float
    ts: datetime
    trade: object = None

    def pnl(self, price):
        direction = 1 if self.spec["side"] == "buy" else -1
        return direction * (price - self.price) * self.units


class Simulation:
    def __init__(self, cfg, ref, quotes, listings, expiries):
        self.cfg, self.ref, self.quotes = cfg, ref, quotes
        self.listings, self.expiries = listings, expiries
        self.positions = []
        self.trades, self.cycles, self.equity, self.adjustments = [], [], [], []
        self.warnings = []
        self.pending, self.leg_exits = None, {}
        self.cycle = 0
        self.reference = self.booked = self.peak = self.drawdown = self.best = 0
        self.incomplete = False

    def _warn(self, ts, message):
        self.warnings.append(f"{_stamp(ts)}: {message}")

    def _candidate(self, ts, witness, bar):
        expiry = _expiry(ts, self.cfg, self.listings, self.expiries)
        if expiry is None:
            return None
        result = []
        for i, leg in enumerate(self.cfg["legs"], 1):
            contract = _strike(leg, expiry, witness, bar, self.cfg["interval"])
            if contract not in bar:
                return None
            result.append(Position(i, contract, leg, leg["quantity"] * self.cfg["lot_size"],
                                   bar[contract].open, ts))
        return result

    def _start(self, positions, witness):
        self.positions = positions
        self.reference = witness
        self.cycle += 1
        self.best = 0
        self.pending, self.leg_exits = None, {}

    def _open_positions(self):
        return [p for p in self.positions if p.trade is None]

    def _close(self, p, ts, bar, reason):
        price = bar[p.contract].open
        value = _cash(p.pnl(price))
        p.trade = dict(cycle=self.cycle, leg=p.leg, symbol=self.cfg["symbol"],
                       expiry=p.contract.expiry.isoformat(), strike=p.contract.strike,
                       right=p.contract.right, side=p.spec["side"], quantity=p.units,
                       lots=p.spec["quantity"], entry_time=_stamp(p.ts),
                       exit_time=_stamp(ts), entry_price=p.price, exit_price=price,
                       pnl=value, reason=reason)
        self.booked = _cash(self.booked + value)
        self.trades.append(p.trade)

    def _end(self, ts, reason):
        self.cycles.append(dict(cycle=self.cycle, entry_time=_stamp(self.positions[0].ts),
                                exit_time=_stamp(ts), reason=reason,
                                pnl=_cash(sum(p.trade["pnl"] for p in self.positions))))
        self.positions = []
        self.pending, self.leg_exits = None, {}

    def _value(self, bar, at="close"):
        if any(p.contract not in bar for p in self._open_positions()):
            return None
        return sum(p.pnl(getattr(bar[p.contract], at)) if p.trade is None else p.trade["pnl"]
                   for p in self.positions)

    def _record(self, ts, value):
        value = _cash(value)
        self.peak = max(self.peak, value)
        drawdown = _cash(self.peak - value)
        self.drawdown = max(self.drawdown, drawdown)
        self.equity.append(dict(timestamp=_stamp(ts), pnl=value, drawdown=drawdown))

    def _risk(self, bar, value, day_start):
        c = self.cfg
        if value is not None:
            self.best = max(self.best, value)
            points = value / c["lot_size"]
            already_realized = sum(p.trade["pnl"] for p in self.positions if p.trade)
            daily_value = self.booked - day_start - already_realized + value
            limits = (
                (c["loss_limit"], -daily_value, "strategy_loss"),
                (c["profit_limit"], daily_value, "strategy_profit"),
                (c["premium_stop"], -points, "combined_stop"),
                (c["premium_target"], points, "combined_target"),
                (c["breakeven"], self.best, "breakeven"),
                (c["trailing_stop"], self.best - value, "trailing_stop"),
            )
            for threshold, observed, reason in limits:
                if threshold is not None and observed >= threshold:
                    if reason == "breakeven" and value > 0:
                        continue
                    if reason == "trailing_stop" and self.best <= 0:
                        continue
                    return reason
        for p in self._open_positions():
            if p.contract not in bar or p.leg in self.leg_exits:
                continue
            points = p.pnl(bar[p.contract].close) / p.units
            if p.spec["stop"] is not None and -points >= p.spec["stop"]:
                self.leg_exits[p.leg] = "leg_stop"
            elif p.spec["target"] is not None and points >= p.spec["target"]:
                self.leg_exits[p.leg] = "leg_target"
        return None

    def _log(self, ts, action, reason, reference, signal=None):
        self.adjustments.append(dict(timestamp=_stamp(ts), action=action, reason=reason,
                                     reference=reference, signal_time=_stamp(signal) if signal else None))

    def run_day(self, stamps):
        entered = False
        day_start = self.booked
        reentries = 0
        warned_entry = warned_fill = False
        missed_marks = 0
        begin, end = self.cfg["entry"], self.cfg["exit"]
        date = stamps[0].date()
        scheduled_exit = datetime.combine(date, end, IST)
        # Exits are scheduled by the clock, never moved to the next observed session.
        # An option-only square-off timestamp is safe: it needs no underlying price.
        timeline = sorted(set(ts for ts in stamps if begin <= ts.time() <= end) | {scheduled_exit})
        for ts in timeline:
            source = self.ref.get(ts)
            bar = self.quotes.get(ts, {})
            live = self._open_positions()
            if ts == scheduled_exit:
                if live:
                    if all(p.contract in bar for p in live):
                        for p in live:
                            self._close(p, ts, bar, "square_off")
                        self._end(ts, "square_off")
                    else:
                        self._warn(ts, "Missing square-off premium; open legs were not force-priced")
                        self.incomplete = True
                elif not entered and any(begin <= s.time() < end for s in stamps):
                    self._warn(ts, "No complete entry was filled in this session")
                if entered and not self.incomplete:
                    self._record(ts, self.booked)
                break
            if not entered:
                legs = self._candidate(ts, source.open, bar)
                if legs:
                    self._start(legs, source.open)
                    entered = True
                elif not warned_entry:
                    self._warn(ts, "Entry deferred: expiry or one or more premiums unavailable")
                    warned_entry = True
            elif live and self.pending:
                reason, signal = self.pending
                replacement = self._candidate(ts, source.open, bar) if reason == "offset" else None
                can_execute = all(p.contract in bar for p in live) and (reason != "offset" or replacement)
                if can_execute:
                    for p in live:
                        self._close(p, ts, bar, reason)
                    self._end(ts, reason)
                    if replacement:
                        self._start(replacement, source.open)
                        self._log(ts, "reentry", reason, source.open, signal)
                        reentries += 1
                elif not warned_fill:
                    self._warn(ts, "Pending order deferred: no complete synchronized quote set")
                    warned_fill = True
            elif live:
                for p in live:
                    if p.leg in self.leg_exits and p.contract in bar:
                        self._close(p, ts, bar, self.leg_exits.pop(p.leg))
                if not self._open_positions():
                    self._end(ts, "leg_exits")
            if not self.positions:
                if entered:
                    self._record(ts, self.booked)
                continue
            value = self._value(bar)
            if value is None:
                missed_marks += 1
            else:
                closed_in_cycle = sum(p.trade["pnl"] for p in self.positions if p.trade)
                self._record(ts, self.booked - closed_in_cycle + value)
            if self.pending is None or self.pending[0] == "offset":
                reason = self._risk(bar, value, day_start)
                if reason:
                    self.pending = reason, ts
                elif (not self.pending and not self.leg_exits and
                      len(self._open_positions()) == len(self.positions) and
                      self.cfg["offset_points"] is not None and
                      (self.cfg["max_reentries"] is None or reentries < self.cfg["max_reentries"]) and
                      abs(source.close - self.reference) >= self.cfg["offset_points"]):
                    self.pending = "offset", ts
                if self.pending and self.pending[0] == "offset" and self.leg_exits:
                    self.pending = None
        if missed_marks:
            self._warn(stamps[-1], f"Omitted {missed_marks} equity marks with missing premiums")

    def run(self):
        by_day = defaultdict(list)
        for t in sorted(self.ref):
            by_day[t.date()].append(t)
        for stamps in by_day.values():
            self.run_day(stamps)
            if self.incomplete:
                break
        return self.result()

    def result(self):
        p = [c["pnl"] for c in self.cycles]
        wins, losses = [v for v in p if v > 0], [v for v in p if v < 0]

        def performance(length):
            periods = {}
            for trade in self.trades:
                key = trade["exit_time"][:length]
                periods[key] = _cash(periods.get(key, 0) + trade["pnl"])
            count = defaultdict(int)
            for c in self.cycles:
                count[c["exit_time"][:length]] += 1
            return [dict(period=k, pnl=v, trades=count[k]) for k, v in sorted(periods.items())]

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=TRADE_FIELDS)
        writer.writeheader()
        writer.writerows(self.trades)
        open_legs = [dict(cycle=self.cycle, leg=p.leg, strike=p.contract.strike,
                          right=p.contract.right, expiry=p.contract.expiry.isoformat(),
                          quantity=p.units, entry_time=_stamp(p.ts)) for p in self._open_positions()]
        metrics = dict(net_pnl=self.booked, total_trades=len(p), leg_trades=len(self.trades),
                       win_rate=round(100 * len(wins) / len(p), 2) if p else None,
                       profit_factor=round(sum(wins) / -sum(losses), 4) if losses else None,
                       max_drawdown=self.drawdown, complete=not self.incomplete,
                       adjustments=len(self.adjustments))
        from .performance import attribution
        by_leg = attribution(self.trades, lambda t: t["leg"])
        return dict(by_leg=by_leg, metrics=metrics, trades=self.trades, cycles=self.cycles, daily=performance(10),
                    monthly=performance(7), equity=self.equity, adjustments=self.adjustments,
                    warnings=self.warnings, open_legs=open_legs, trade_csv=buf.getvalue())


def run_options(underlying_csv, options_csv, config):
    """Run a reproducible, offline intraday options backtest."""
    settings = _config(config)
    return Simulation(settings, *_load(underlying_csv, options_csv, settings)).run()
