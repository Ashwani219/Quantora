"""Replay executions from existing simulated strategies without changing signals."""

from decimal import Decimal, InvalidOperation


INDIA_SEGMENTS = {
    "NSE": {"nse_equity_intraday", "nse_equity_delivery", "nse_futures"},
    "MCX": {"mcx_futures"},
}


def _finite(value, label, *, zero=True):
    try:
        x = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"Invalid {label} in source backtest") from None
    if not x.is_finite() or x < 0 or (not zero and x == 0):
        raise ValueError(f"Invalid {label} in source backtest")
    return str(x)


def options_executions(result):
    """Convert each filled leg to two independently charged orders.

    For an atomic strategy roll, existing exits precede fresh entries on the
    same timestamp. No exercise is inferred from an expiry date.
    """
    if not isinstance(result, dict) or not isinstance(result.get("metrics"), dict):
        raise ValueError("Start with a completed Options Lab backtest")
    if result["metrics"].get("complete") is not True:
        raise ValueError("Unresolved option legs: cannot price a complete backtest. Fix the missing fills first.")
    trades = result.get("trades")
    if not isinstance(trades, list) or not trades:
        raise ValueError("No filled options trades to compare")
    result_rows = []
    trade_ids = set()
    for trade in trades:
        if not isinstance(trade, dict):
            raise ValueError("Invalid options trade")
        try:
            root, right = trade["symbol"], trade["right"]
            if root not in {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"} or right not in {"CE", "PE"}:
                raise ValueError("Invalid option contract in source backtest")
            contract = f'{root}:{trade["expiry"]}:{trade["strike"]}:{right}'
            signature = (int(trade["cycle"]), int(trade["leg"]))
            if signature in trade_ids:
                raise ValueError("Duplicate option leg in source backtest")
            trade_ids.add(signature)
            side = trade["side"]
            if side not in ("buy", "sell"):
                raise ValueError("Invalid option side in source backtest")
            reversed_side = "sell" if side == "buy" else "buy"
            qty = _finite(trade["quantity"], "quantity", zero=False)
            for edge, direction, gross in (("entry", side, "0"), ("exit", reversed_side, str(trade["pnl"]))):
                oid = f"options-{signature[0]}-{signature[1]}-{edge}"
                row = dict(id=oid, order_id=oid, timestamp=trade[f"{edge}_time"],
                           segment="nse_options", symbol=contract, side=direction,
                           quantity=qty, price=_finite(trade[f"{edge}_price"], "premium"),
                           gross_pnl=gross)
                result_rows.append((row, signature, edge))
        except (KeyError, TypeError):
            raise ValueError("Options trade log is missing an execution field") from None
    result_rows.sort(key=lambda x: (x[0]["timestamp"], x[1][0],
                                    0 if x[2] == "entry" else 1, x[1][1]))
    return [row for row, _, _ in result_rows]


def backtest_executions(result, segment, symbol):
    """Classify audited Part 1 fills under a user-confirmed exchange segment."""
    if not isinstance(result, dict) or not isinstance(result.get("charge_exchange"), str):
        raise ValueError("Run an Indian market backtest before importing its fills")
    exchange = result["charge_exchange"]
    allowed = INDIA_SEGMENTS.get(exchange, set())
    if segment not in allowed:
        raise ValueError("Select a charge segment that matches the source exchange")
    if not isinstance(symbol, str) or not symbol.strip() or symbol != result.get("charge_symbol"):
        raise ValueError("Use the instrument from the source backtest")
    fills = result.get("charge_executions")
    if not isinstance(fills, list) or not fills:
        raise ValueError("No eligible fills. Run with legacy fees and slippage set to zero.")
    if segment == "nse_equity_delivery" and any(
        t["side"] == -1 for t in result.get("trades", []) if isinstance(t, dict)
    ):
        raise ValueError("A simulated short cannot be imported as NSE equity delivery")
    return [{**row, "segment": segment, "symbol": symbol} for row in fills]
