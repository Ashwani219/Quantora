"""Offline Indian execution charge estimates with dated rates and explicit gaps."""
from collections import defaultdict
import csv
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import io
import json
from pathlib import Path

from .india import IST, _timestamp

ROOT = Path(__file__).resolve().parent
SEGMENTS = (
    "nse_equity_intraday", "nse_equity_delivery", "nse_futures", "nse_options",
    "mcx_futures", "mcx_options",
)
CHARGES = ("brokerage", "stt", "ctt", "exchange", "sebi", "stamp", "ipft", "dp", "gst", "slippage")
ZERO = Decimal(0)
PAISE = Decimal("0.01")


def dec(value, label, *, signed=False):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError(f"Invalid {label}")
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"Invalid {label}") from None
    if not d.is_finite() or abs(d) > Decimal("1e18") or (not signed and d < 0):
        raise ValueError(f"Invalid {label}")
    return d


def money(value):
    return value.quantize(PAISE, rounding=ROUND_HALF_UP)


def day(value):
    try:
        if not isinstance(value, str):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("Dates must be YYYY-MM-DD") from None


def reading(path, key):
    p = ROOT / path
    if not p.is_file():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else data.get(key, [])


def schedules(rows):
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid rate row")
        segments = row.get("segments", [row.get("segment")])
        start, end = day(row.get("start", row.get("from"))), row.get("end", row.get("to"))
        end = day(end) if end else date.max
        side = row.get("side", "both")
        base = row.get("base", "turnover")
        commodity = row.get("commodity")
        charge = row.get("charge")
        rounding = row.get("round", "paise")
        if (not isinstance(segments, list) or not segments or any(x not in SEGMENTS for x in segments)
                or end < start or side not in ("buy", "sell", "both", "exercise")
                or base not in ("turnover", "premium", "intrinsic", "underlying", "services", "settlement", "notional")
                or commodity not in (None, "agricultural", "non_agricultural")
                or charge not in CHARGES[1:-1] or rounding not in ("rupee", "paise", None)):
            raise ValueError("Invalid statutory rate definition")
        rate = dec(row.get("rate"), "statutory rate")
        if rate > 1:
            raise ValueError("A statutory rate must be a fraction, not a percentage")
        if base == "services" and charge != "gst" or charge == "gst" and base != "services":
            raise ValueError("Only GST uses the services base")
        yield (segments, start, end, side, base, charge, rate,
               row.get("source") or "User override", rounding, commodity)


def matched(row, f, charge, exact=True):
    segments, start, end, side, _, name, _, _, _, commodity = row
    return (name == charge and f["segment"] in segments and start <= f["day"] <= end
            and (commodity is None or commodity == f["commodity"])
            and (side == "exercise" if f["event"] == "exercise"
                 else side != "exercise" and (not exact or side in ("both", f["side"]))))


def rate_at(rates, overrides, f, charge):
    for rows in (overrides, rates):
        candidates = [r for r in rows if matched(r, f, charge)]
        if len(candidates) > 1:
            raise ValueError(f"Overlapping {charge} rates for {f['segment']} on {f['day']}")
        if candidates:
            return candidates[0]
    if any(matched(r, f, charge, False) for r in (*overrides, *rates)):
        return False  # known schedule, other execution side
    return None


def plan_rows(plan, d):
    start = plan.get("start", plan.get("from"))
    end = plan.get("end", plan.get("to"))
    return (start is None or day(start) <= d) and (end is None or day(end) >= d)


def fills(raw, slip):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 50000:
        raise ValueError("Provide 1 to 50,000 executions")
    if not isinstance(slip, dict):
        raise ValueError("Slippage must be an object")
    model = slip.get("model", "zero")
    if model not in ("zero", "fixed", "percentage", "ticks", "spread"):
        raise ValueError("Unknown slippage model")
    n = dec(slip.get("value", 0), "slippage value")
    if model == "ticks" and n != n.to_integral_value():
        raise ValueError("Tick slippage needs a whole number of ticks")
    seen = set()
    result = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("Each execution must be an object")
        key, ts = item.get("id"), item.get("timestamp")
        if not isinstance(key, (str, int)) or isinstance(key, bool) or not str(key):
            raise ValueError("Every execution needs a unique id")
        key = str(key)
        if key in seen:
            raise ValueError(f"Duplicate execution id: {key}")
        seen.add(key)
        if not isinstance(ts, str):
            raise ValueError("Every execution needs a timestamp")
        try:
            ts = _timestamp(ts, IST)
        except (TypeError, ValueError, OverflowError, OSError):
            raise ValueError("Invalid execution timestamp") from None
        segment, side, symbol = (item.get(x) for x in ("segment", "side", "symbol"))
        event = item.get("event", "trade")
        if segment not in SEGMENTS or side not in ("buy", "sell"):
            raise ValueError("Invalid segment or side")
        if not isinstance(symbol, str) or not symbol.strip() or len(symbol) > 80:
            raise ValueError("Every execution needs an instrument")
        if event not in ("trade", "exercise") or (event == "exercise" and not segment.endswith("_options")):
            raise ValueError("Exercise is only applicable to options")
        settlement_type = item.get("settlement_type")
        if event == "exercise" and settlement_type not in (
                "cash" if segment == "nse_options" else "futures",):
            raise ValueError("Exercise or assignment requires settlement_type cash for NSE or futures for MCX; physical settlement is not modeled")
        p, q = dec(item.get("price"), "fill price"), dec(item.get("quantity"), "quantity")
        if q <= 0:
            raise ValueError("Quantity must be positive")
        commodity = item.get("commodity")
        if commodity not in (None, "agricultural", "non_agricultural"):
            raise ValueError("Invalid commodity classification")
        order = item.get("order_id", key)
        if not isinstance(order, (str, int)) or isinstance(order, bool) or not str(order):
            raise ValueError("Invalid order id")
        applied = item.get("slippage_applied", False)
        dp_eligible = item.get("dp_eligible", True)
        if not isinstance(applied, bool) or not isinstance(dp_eligible, bool):
            raise ValueError("Invalid execution flag")
        delta = ZERO
        if not applied and event == "trade":
            if model == "fixed":
                delta = n
            elif model == "percentage":
                delta = p * n / 100
            elif model == "ticks":
                tick = dec(item.get("tick_size"), "tick size")
                if tick <= 0:
                    raise ValueError("Tick size must be positive")
                delta = n * tick
            elif model == "spread":
                delta = dec(item.get("spread"), "bid-ask spread") / 2
        effective = p + (delta if side == "buy" else -delta)
        if effective < 0:
            raise ValueError("Slippage would produce a negative execution price")
        gross = item.get("gross_pnl")
        result.append(dict(id=key, order_id=str(order), timestamp=ts.isoformat(), day=ts.date(),
                           side=side, segment=segment, symbol=symbol.strip().upper(), event=event,
                           quantity=q, price=p, effective_price=effective, turnover=effective*q, commodity=commodity,
                           slippage=money(delta*q), gross_pnl=None if gross is None else money(dec(gross, "gross P&L", signed=True)),
                           dp_eligible=dp_eligible, slippage_applied=applied,
                           intrinsic=next((dec(item[k], "exercise intrinsic value") * q for k in ("exercise_value", "intrinsic_value") if item.get(k) is not None), None),
                           **{base: dec(item[base + "_value"], base + " value") * q
                              if item.get(base + "_value") is not None else None
                              for base in ("underlying", "settlement", "notional")}))
    return sorted(result, key=lambda f: f["timestamp"])


def _plan_price(rule, turnover):
    if not isinstance(rule, dict):
        raise ValueError("Each brokerage segment needs a rule")
    if not any(k in rule for k in ("fixed", "rate")):
        raise ValueError("Brokerage plan is missing its pricing model")
    fixed = dec(rule.get("fixed", 0), "fixed brokerage")
    percent = dec(rule.get("rate", 0), "brokerage fraction")
    floor = dec(rule.get("minimum", 0), "minimum brokerage")
    min_rate = rule.get("minimum_rate", rule.get("min_rate"))
    if min_rate is not None:
        min_rate = dec(min_rate, "minimum brokerage fraction")
        if min_rate > 1:
            raise ValueError("Invalid minimum brokerage fraction")
        floor = min(floor, min_rate * turnover)
    cap = dec(rule["cap"], "brokerage cap") if rule.get("cap") is not None else None
    if percent > 1 or (cap is not None and floor > cap):
        raise ValueError("Invalid brokerage rate/minimum/cap")
    amount = max(floor, fixed + percent * turnover)
    return money(min(amount, cap) if cap is not None else amount)


def _csv(rows, fields):
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    def spreadsheet_safe(row):
        return {k: ("'" + v if k in ("id", "order_id", "symbol", "name")
                    and isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v)
                for k, v in row.items()}
    writer.writerows(spreadsheet_safe(row) for row in rows)
    return out.getvalue()


def _stringify(value):
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _stringify(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_stringify(x) for x in value]
    return value


def run_plan(name, instances, fs, rates, overrides, snapshot=None):
    warnings, brokerage, broker_provenance = set(), {}, {}
    selected = {}
    if snapshot:
        warnings.add(f"What-if: {name} brokerage and DP use the {snapshot} snapshot; statutory charges still use the execution date.")
    for f in fs:
        key = f["day"]
        if key not in selected:
            valid = [p for p in instances if plan_rows(p, snapshot or key)]
            if len(valid) > 1:
                raise ValueError(f"Overlapping brokerage schedules for {name} on {key}")
            selected[key] = valid[0] if valid else {}
    orders = defaultdict(list)
    order_turnovers = {}
    for f in fs:
        orders[f["order_id"]].append(f)
    for group in orders.values():
        first = group[0]
        keys = ("day", "side", "event", "segment", "symbol", "commodity")
        if any(any(x[k] != first[k] for k in keys) for x in group):
            raise ValueError(f"Inconsistent fills for order {first['order_id']}")
        broker = selected[first["day"]]
        broker_provenance[first["order_id"]] = (broker.get("source", "Custom plan") +
                                                 (f" (what-if brokerage snapshot {snapshot})" if snapshot else "")) if broker else None
        rules = broker.get("brokerage", {})
        if not isinstance(rules, dict):
            raise ValueError("Brokerage rules must be an object")
        rule_key = first["segment"]
        if first["event"] == "exercise":
            rule_key += "_exercise" if first["side"] == "buy" else "_assignment"
        rule = rules.get(rule_key, rules.get("all") if first["event"] == "trade" else None)
        turn = sum((f["turnover"] for f in group), ZERO)
        order_turnovers[first["order_id"]] = turn
        if rule is None:
            amount = None
            warnings.add(f"Missing {name} brokerage for {rule_key} on {first['day']}")
        else:
            amount = _plan_price(rule, turn)
        prev, cumulative = ZERO, ZERO
        for index, f in enumerate(group):
            cumulative += f["turnover"]
            if amount is None:
                brokerage[f["id"]] = None
                continue
            portion = (amount if index + 1 == len(group) else
                       money(amount * cumulative / turn) if turn else ZERO)
            brokerage[f["id"]] = portion - prev
            prev = portion
    rows = []
    dp_seen = set()
    for f in fs:
        p = selected[f["day"]]
        computed = dict.fromkeys(CHARGES, ZERO)
        sources = {}
        computed["brokerage"], computed["slippage"] = brokerage[f["id"]], f["slippage"]
        if broker_provenance[f["order_id"]]:
            sources["brokerage"] = broker_provenance[f["order_id"]]
        tax = "stt" if f["segment"].startswith("nse") else "ctt"
        required = {tax, "exchange", "sebi", "stamp", "ipft", "gst"} if f["event"] == "trade" else {tax, "sebi"}
        grouping = p.get("dp_grouping", "day")
        if grouping not in ("day", "order"):
            raise ValueError("Invalid broker DP grouping")
        dp_key = (f["day"], f["symbol"]) if grouping == "day" else f["order_id"]
        if (f["segment"] == "nse_equity_delivery" and f["side"] == "sell" and
                f["event"] == "trade" and f["dp_eligible"] and dp_key not in dp_seen):
            dp_seen.add(dp_key)
            if p.get("dp_fixed") is None:
                computed["dp"] = None
                warnings.add(f"Missing {name} delivery DP fee on {f['day']}")
            else:
                dp_amount = dec(p["dp_fixed"], "DP charges")
                depository = p.get("dp_depository")
                if depository is not None:
                    dp_amount += dec(depository, "depository-only fee")
                waiver = p.get("dp_waive_broker_below")
                if waiver is not None and order_turnovers[f["order_id"]] < dec(waiver, "DP waiver threshold"):
                    dp_amount = dec(p.get("dp_depository"), "depository-only fee")
                computed["dp"] = money(dp_amount)
                sources["dp"] = p.get("dp_source", p.get("source", "Custom plan")) + (
                    f" (what-if brokerage snapshot {snapshot})" if snapshot else "")
        for charge in (tax, "exchange", "sebi", "stamp", "ipft", "gst"):
            # The exercise STT/CTT is payable by the option purchaser, not the
            # assigned writer. The SEBI settlement fee is a separate charge.
            if f["event"] == "exercise" and charge == tax and f["side"] == "sell":
                continue
            rule = rate_at(rates, overrides, f, charge)
            # An explicitly priced exercise brokerage may itself incur GST.
            if f["event"] == "exercise" and charge == "gst" and any(
                    computed[x] not in (None, ZERO) for x in ("brokerage", "exchange", "sebi", "ipft")):
                required.add("gst")
                if rule is None:
                    rule = rate_at(rates, overrides, {**f, "event": "trade"}, "gst")
            if rule is False:
                continue
            if rule is None:
                if charge in required:
                    computed[charge] = None
                    warnings.add(f"Missing {charge.upper()} rate for {f['segment']} {f['event']} on {f['day']}")
                continue
            _, _, _, _, base, _, rate, source, rounding, _ = rule
            if base == "services":
                taxable = [computed[x] for x in ("brokerage", "exchange", "sebi", "ipft", "dp")]
                amount = None if any(x is None for x in taxable) else sum(taxable, ZERO)
            else:
                amount = f["turnover"] if base in ("turnover", "premium") else f[base]
            if amount is None:
                computed[charge] = None
                warnings.add(f"Missing {base} base for {charge.upper()} on {f['day']}")
            else:
                computed[charge] = (rate * amount).quantize(Decimal("1") if rounding == "rupee" else PAISE,
                                                             rounding=ROUND_HALF_UP)
            sources[charge] = source
        known = money(sum((x for x in computed.values() if x is not None), ZERO))
        charge_total = known if all(x is not None for x in computed.values()) else None
        gross = f["gross_pnl"]
        keep = ("id", "order_id", "timestamp", "symbol", "segment", "side", "event", "quantity",
                "price", "effective_price", "turnover", "gross_pnl")
        rows.append(dict({x: f[x] for x in keep}, **computed, known_expenses=known,
                         expenses=charge_total, net_pnl=(gross-charge_total if gross is not None and
                                                        charge_total is not None else None),
                         sources=sources))
    if any(f["slippage_applied"] for f in fs):
        warnings.add("Execution prices marked as already slipped were not charged simulated slippage again.")
    return summary(name, rows, warnings)


def summary(name, rows, warnings):
    def aggregate(items):
        out = {}
        for key in (*CHARGES, "gross_pnl", "net_pnl", "expenses", "known_expenses"):
            values = [x[key] for x in items]
            out[key] = None if any(x is None for x in values) else money(sum(values, ZERO))
        return out
    periods = {"daily": {}, "monthly": {}}
    eq = []
    gross_run = net_run = ZERO
    charges_run = ZERO
    for r in rows:
        for key, length in (("daily", 10), ("monthly", 7)):
            periods[key].setdefault(r["timestamp"][:length], []).append(r)
        gross_run = None if gross_run is None or r["gross_pnl"] is None else gross_run + r["gross_pnl"]
        net_run = None if net_run is None or r["net_pnl"] is None else net_run + r["net_pnl"]
        charges_run += r["known_expenses"]
        eq.append(dict(timestamp=r["timestamp"], gross_pnl=gross_run, net_pnl=net_run,
                       cumulative_charges=charges_run))
    p = {k: [dict(period=d, **aggregate(items)) for d, items in group.items()]
         for k, group in periods.items()}
    totals = aggregate(rows)
    totals["cost_pct"] = (money(totals["expenses"] / totals["gross_pnl"] * 100)
                          if totals["expenses"] is not None and totals["gross_pnl"] is not None and
                          totals["gross_pnl"] > 0 else None)
    srows = [{**r, "sources": json.dumps(r["sources"], ensure_ascii=False)} for r in _stringify(rows)]
    return dict(name=name, complete=totals["expenses"] is not None,
                warnings=sorted(warnings), executions=rows, totals=totals, equity=eq, **p,
                reports=dict(executions_csv=_csv(srows, list(srows[0])),
                             daily_csv=_csv(_stringify(p["daily"]),["period", *aggregate(rows)]),
                             monthly_csv=_csv(_stringify(p["monthly"]),["period", *aggregate(rows)]),
                             summary_csv=_csv([_stringify(totals)], list(totals)),
                             contract_note="SIMULATED COST STATEMENT — not an official contract note\n"
                                           f"Plan: {name}\n"
                                           + "\n".join(f"{k}: {v if v is not None else 'unavailable'}"
                                                       for k, v in totals.items())
                                           + "\n" + "\n".join(sorted(warnings))))


def calculate_charges(payload):
    """Price recorded fills under one or more plans without re-running decisions."""
    if not isinstance(payload, dict):
        raise ValueError("Charges settings must be an object")
    with localcontext() as ctx:
        ctx.prec = 50
        rates = list(schedules(reading("charges_statutory.json", "schedules")))
        raw_overrides = payload.get("rate_overrides", [])
        if not isinstance(raw_overrides, list) or len(raw_overrides) > 500:
            raise ValueError("Provide up to 500 statutory overrides")
        overrides = list(schedules(raw_overrides))
        presets = reading("indian_brokers.json", "plans")
        fs = fills(payload.get("executions"), payload.get("slippage", {}))
        requested = payload.get("plans")
        if not isinstance(requested, list) or not 1 <= len(requested) <= 8:
            raise ValueError("Provide one to eight brokerage plans")
        results = []
        snapshot = day(payload["broker_snapshot_date"]) if payload.get("broker_snapshot_date") is not None else None
        for plan in requested:
            if isinstance(plan, str):
                instances = [p for p in presets if p.get("name", "").casefold() == plan.casefold()]
                if not instances:
                    raise ValueError(f"Unknown brokerage preset: {plan}")
                name = instances[0]["name"]
            elif isinstance(plan, dict) and isinstance(plan.get("name"), str) and plan["name"].strip():
                name, instances = plan["name"], [plan]
            else:
                raise ValueError("Custom brokerage plans need a name")
            if any(r["name"].casefold() == name.casefold() for r in results):
                raise ValueError(f"Duplicate brokerage plan: {name}")
            applicable_snapshot = snapshot if isinstance(plan, str) else None
            if applicable_snapshot and not any(plan_rows(p, applicable_snapshot) for p in instances):
                raise ValueError(f"No {name} brokerage snapshot for {applicable_snapshot}")
            results.append(run_plan(name, instances, fs, rates, overrides, applicable_snapshot))
        comparison = [dict(name=r["name"], gross_pnl=r["totals"]["gross_pnl"],
                           expenses=r["totals"]["expenses"], net_pnl=r["totals"]["net_pnl"],
                           complete=r["complete"]) for r in results]
        return _stringify(dict(plans=results, comparison=comparison,
                               comparison_csv=_csv(_stringify(comparison), list(comparison[0])),
                               warnings=[]))
