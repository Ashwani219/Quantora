"""Compile four bounded rule groups to events on completed candles."""
from math import isfinite
from .advanced import adx, macd
from .indicators import ema, rsi, atr

ACTIONS = ("long", "short", "exit_long", "exit_short")


def compile_rules(groups, indices, fast, slow, period, rules):
    if not isinstance(rules, dict) or set(rules) != {*ACTIONS, "cooldown", "repeat"}:
        raise ValueError("Expected four rule groups and re-entry settings")
    delay = rules["cooldown"]
    if type(delay) is not int or not 0 <= delay <= 20000 or type(rules["repeat"]) is not bool:
        raise ValueError("Invalid cooldown or re-entry mode")
    prices = [b.close for b in groups]
    lines = {k: [getattr(b, k) for b in groups] for k in ("open", "high", "low", "close")}
    lines.update(fast=ema(prices, fast), slow=ema(prices, slow),
                 adx=adx(groups, period), rsi=rsi(prices), atr=atr(groups),
                 macd=macd(prices)[2])
    for key, warmup in (("fast", fast-1), ("slow", slow-1), ("macd", 33)):
        for i in range(min(warmup, len(groups))):
            lines[key][i] = None

    def condition(row):
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError("Invalid comparison")
        left, op, right = row
        if not isinstance(left, str) or left not in lines or op not in (">", "<", ">=", "<=", "up", "down"):
            raise ValueError("Invalid indicator or operator")
        if isinstance(right, str) and right in lines:
            rhs = lines[right]
        elif type(right) in (int, float) and isfinite(right):
            rhs = [right] * len(groups)
        else:
            raise ValueError("Expected a number or indicator")
        lhs = lines[left]

        def matches(i):
            a, b = lhs[i], rhs[i]
            if a is None or b is None:
                return False
            if op in ("up", "down"):
                if not i or lhs[i-1] is None or rhs[i-1] is None:
                    return False
                if op == "up":
                    return lhs[i-1] <= rhs[i-1] and a > b
                return lhs[i-1] >= rhs[i-1] and a < b
            return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
        return matches

    def group(spec):
        if not isinstance(spec, dict) or spec.get("mode") not in ("all", "any"):
            raise ValueError("Choose AND or OR")
        rows = spec.get("rows")
        if not isinstance(rows, list) or len(rows) > 8:
            raise ValueError("Use at most eight conditions per group")
        checks = [condition(row) for row in rows]
        combine = all if spec["mode"] == "all" else any
        return lambda i: bool(checks) and combine(check(i) for check in checks)

    checks = [group(rules[k]) for k in ACTIONS]
    if not any(rules[k]["rows"] for k in ACTIONS[:2]):
        raise ValueError("Add a long or short entry")
    events = {}
    previous = (False, False)
    for i, index in enumerate(indices):
        buy, sell, exit_long, exit_short = (check(i) for check in checks)
        if not (buy and sell):
            if buy and (rules["repeat"] or not previous[0]) and not exit_long:
                events[index] = 1
            elif sell and (rules["repeat"] or not previous[1]) and not exit_short:
                events[index] = -1
        previous = buy, sell
        events[index] = (events.get(index, 0), exit_long, exit_short)
    return events, delay
