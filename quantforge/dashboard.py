"""Serve a local, offline strategy backtest dashboard using Quantora's engine."""

import argparse
import csv
import json
import io
import math
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from . import backtest, load
from .indicators import _trend_details
from .strategies import _crossover_details


from .performance import performance
from .indicators import ema, rsi
from .advanced import macd
from .engine import _resample_with_indices
from .india import INSTRUMENTS, prepare

HOST = "127.0.0.1"
PORT = 8766
MAX_BODY = 2 * 1024 * 1024
MAX_OPTIONS_BODY = 16 * 1024 * 1024
MAX_ADVANCED_BODY = 4 * 1024 * 1024
MAX_BARS = 20_000
ROOT = Path(__file__).resolve().parent
FILES = {
    "/": (ROOT / "dashboard.html", "text/html; charset=utf-8"),
    "/advanced-charts": (ROOT / "advanced_charts.html", "text/html; charset=utf-8"),
    "/advanced-charts.js": (ROOT / "advanced_charts.js", "text/javascript; charset=utf-8"),
    "/advanced-charts.css": (ROOT / "advanced_charts.css", "text/css; charset=utf-8"),
    "/api/advanced-charts/sample/underlying": (
        ROOT.parent / "examples" / "nifty_renko_underlying.csv", "text/csv; charset=utf-8"),
    "/api/advanced-charts/sample/premiums": (
        ROOT.parent / "examples" / "nifty_renko_premiums.csv", "text/csv; charset=utf-8"),
    "/multi-timeframe": (ROOT / "mtf.html", "text/html; charset=utf-8"),
    "/mtf.js": (ROOT / "mtf.js", "text/javascript; charset=utf-8"),
    "/mtf.css": (ROOT / "mtf.css", "text/css; charset=utf-8"),
    "/api/multi-timeframe/sample": (
        ROOT.parent / "examples" / "silver_mtf_synthetic.csv", "text/csv; charset=utf-8"),
    "/indian-options": (ROOT / "indian_options.html", "text/html; charset=utf-8"),
    "/indian-options.js": (ROOT / "indian_options.js", "text/javascript; charset=utf-8"),
    "/indian-options.css": (ROOT / "indian_options.css", "text/css; charset=utf-8"),
    "/api/options/sample/underlying": (ROOT.parent / "examples" / "nifty_options_underlying.csv", "text/csv; charset=utf-8"),
    "/api/options/sample/premiums": (ROOT.parent / "examples" / "nifty_option_premiums.csv", "text/csv; charset=utf-8"),
    "/charges": (ROOT / "charges.html", "text/html; charset=utf-8"),
    "/charges.js": (ROOT / "charges.js", "text/javascript; charset=utf-8"),
    "/charges.css": (ROOT / "charges.css", "text/css; charset=utf-8"),
    "/api/charges/sample/fills": (
        ROOT.parent / "examples" / "nifty_option_charges_executions.csv", "text/csv; charset=utf-8"),
    "/api/charges/sample/settings": (
        ROOT.parent / "examples" / "nifty_option_charges_config.json", "application/json; charset=utf-8"),
    "/dashboard.js": (ROOT / "dashboard.js", "text/javascript; charset=utf-8"),
    "/dashboard.css": (ROOT / "dashboard.css", "text/css; charset=utf-8"),
    "/api/sample": (ROOT.parent / "examples" / "synthetic.csv", "text/csv; charset=utf-8"),
}
DEFAULTS = dict(strategy="ema_trend", adx_period=14, adx_min=22, fast=9, slow=21, factor=1, capital=100000, lots=1,
                multiplier=1, fee=0, slip=0, stop=None, target=None, trail=None, breakeven=None, confirm="none")


def india_preview(payload):
    if not isinstance(payload, dict) or payload.keys() != {"csv", "india"}:
        raise ValueError("Supply CSV text and Indian market settings")
    try:
        _, preview, _ = prepare(payload["csv"], payload["india"])
    except csv.Error as error:
        raise ValueError(f"Invalid CSV: {error}") from None
    return preview


def run_backtest(payload):
    """Validate upload/settings and return the same simulation as the CLI."""
    if not isinstance(payload, dict) or payload.keys() - (DEFAULTS.keys() | {"csv", "india", "rules"}):
        raise ValueError("Expected an object with csv and supported backtest settings")
    csv_text = payload.get("csv")
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise ValueError("Supply a nonempty CSV text string")
    settings = {**DEFAULTS, **{k: payload[k] for k in DEFAULTS if k in payload}}
    for key in ("fast", "slow", "factor", "lots"):
        value = settings[key]
        if type(value) is not int or not 1 <= value <= MAX_BARS:
            raise ValueError(f"{key} must be an integer from 1 to {MAX_BARS}")
    if settings["fast"] >= settings["slow"]:
        raise ValueError("The fast EMA period must be smaller than the slow period")
    for key in ("capital", "multiplier", "fee", "slip", "stop", "target", "trail", "breakeven"):
        value = settings[key]
        if key in ("stop", "target", "trail", "breakeven") and value is None:
            continue
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{key} must be a finite number")
        if value < 0 or (value == 0 and key not in ("fee", "slip")):
            raise ValueError(f"{key} must be {'nonnegative' if key in ('fee', 'slip') else 'positive'}")

    strategy = settings.pop("strategy")
    adx_period, adx_min = settings.pop("adx_period"), settings.pop("adx_min")
    if strategy not in ("ema_trend", "ema_crossover_adx", "builder"):
        raise ValueError("Select a supported strategy")
    if strategy in ("ema_crossover_adx", "builder"):
        if type(adx_period) is not int or not 2 <= adx_period <= MAX_BARS:
            raise ValueError(f"ADX period must be an integer from 2 to {MAX_BARS}")
        if type(adx_min) not in (int, float) or not 0 <= adx_min <= 100:
            raise ValueError("ADX threshold must be between 0 and 100")

    preview, execution, interval = None, {}, None
    if "india" in payload:
        try:
            bars, preview, execution = prepare(csv_text, payload["india"])
        except csv.Error as error:
            raise ValueError(f"Invalid CSV: {error}") from None
        if execution.pop("blocked"):
            raise ValueError("Cannot run this dataset. " + " ".join(preview["warnings"]))
        interval = execution.pop("interval")
    else:
        # Reuse the public loader unchanged. The temporary CSV is deleted before
        # calculation; no uploads, results, or request bodies are retained.
        try:
            with TemporaryDirectory(prefix="quantforge-") as folder:
                filename = Path(folder) / "bars.csv"
                filename.write_text(csv_text, encoding="utf-8", newline="")
                bars = load(filename)
        except csv.Error as error:
            raise ValueError(f"Invalid CSV: {error}") from None
        except KeyError:
            raise ValueError("CSV needs time, open, high, low and close columns") from None
        except TypeError:
            raise ValueError("Use complete OHLC rows and timestamps in one timezone") from None
    if len(bars) > MAX_BARS:
        raise ValueError(f"CSV can contain at most {MAX_BARS:,} candles")
    fast, slow, factor = (settings.pop(key) for key in ("fast", "slow", "factor"))
    crossover = strategy == "ema_crossover_adx"
    if strategy == "builder":
        signals, warnings = [0] * len(bars), []
    elif crossover:
        signals, warnings = _crossover_details(bars, fast, slow, factor, adx_period, adx_min, interval)
    else:
        signals, warnings = _trend_details(bars, fast, slow, factor, interval)
    confirm = settings.pop("confirm")
    if confirm not in ("none", "rsi", "macd", "both"):
        raise ValueError("Unknown confirmation")
    groups, indices, _ = _resample_with_indices(bars, factor, interval)
    prices = [b.close for b in groups]
    momentum = rsi(prices)
    hist = macd(prices)[2]
    overlays = []
    for period in (fast, slow):
        line = [None] * len(bars)
        for i, value in enumerate(ema(prices, period)):
            right = indices[i+1] if i+1 < len(indices) else len(bars)
            line[indices[i]:right] = [value] * (right - indices[i])
        overlays.append(line)
    if strategy == "builder":
        from .builder import compile_rules
        if confirm != "none":
            raise ValueError("Put confirmation filters in the builder")
        events, delay = compile_rules(groups, indices, fast, slow, adx_period, payload.get("rules"))
        execution = dict(execution, rule_events=events, cooldown=delay)
        if not any(event[0] for event in events.values()):
            warnings.append("No entry matched. Check indicator warm-up and rule thresholds.")
    if confirm != "none":
        previous = active = 0
        for i, left in enumerate(indices):
            desired = signals[left]
            if not crossover or desired != previous:
                passes = True
                if confirm in ("rsi", "both"):
                    passes = momentum[i] is not None and (momentum[i] - 50) * desired > 0
                if confirm in ("macd", "both"):
                    passes = passes and i >= 25 and hist[i] * desired > 0
                active = desired if passes else 0
            previous = desired
            right = indices[i+1] if i+1 < len(indices) else len(bars)
            signals[left:right] = [active] * (right - left)
    run = backtest(bars, signals, reenter=not crossover, **execution, **settings,
                   include_executions=bool(preview) and not settings["fee"] and not settings["slip"])
    return {
        **run, **performance(run, bars, settings["capital"]), "overlays": overlays,
        "strategy": strategy,
        "capital": settings["capital"],
        "warnings": warnings + (preview["warnings"] if preview else []),
        "currency": "INR" if preview else None,
        "charge_exchange": preview["exchange"] if preview else None,
        "charge_symbol": preview["instrument"] if preview else None,
        "bars": [
            {"time": b.time.isoformat(), "open": b.open, "high": b.high,
             "low": b.low, "close": b.close}
            for b in bars
        ],
    }


def options_backtest(payload):
    """Validate the local Options Lab transport envelope."""
    if not isinstance(payload, dict) or payload.keys() != {
        "underlying_csv", "options_csv", "config"
    }:
        raise ValueError("Provide underlying CSV, options CSV and settings")
    if any(not isinstance(payload[key], str) or not payload[key].strip()
           for key in ("underlying_csv", "options_csv")):
        raise ValueError("Provide both nonempty CSV files")
    if not isinstance(payload["config"], dict):
        raise ValueError("Options settings must be an object")
    from .indian_options import run_options

    try:
        return run_options(payload["underlying_csv"], payload["options_csv"], payload["config"])
    except csv.Error as error:
        raise ValueError(f"Invalid CSV: {error}") from None


def _read_execution_csv(raw):
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Provide a nonempty executions CSV")
    reader = csv.DictReader(io.StringIO(raw.lstrip("\ufeff"), newline=""), strict=True)
    headers = reader.fieldnames or []
    required = {"id", "order_id", "timestamp", "segment", "symbol", "side", "quantity", "price"}
    if not required.issubset(headers) or len(headers) != len(set(headers)):
        raise ValueError("CSV header needs id, order_id, timestamp, segment, symbol, side, quantity and price")
    executions = []
    for i, row in enumerate(reader, 2):
        if i > 50001:
            raise ValueError("Execution CSV cannot exceed 50,000 rows")
        if None in row or any(value is None for value in row.values()):
            raise ValueError(f"Execution CSV row {i} has the wrong number of columns")
        if any(value.strip() for value in row.values()):
            record = {key: value.strip() for key, value in row.items() if value.strip()}
            for key in ("slippage_applied", "dp_eligible"):
                if key not in record:
                    continue
                flag = record[key].lower()
                if flag not in ("true", "false", "1", "0"):
                    raise ValueError(f"Execution CSV row {i}: {key} must be true or false")
                record[key] = flag in ("true", "1")
            executions.append(record)
    return executions


def charges_backtest(payload, source=None):
    if not isinstance(payload, dict):
        raise ValueError("Charges settings must be an object")
    payload = dict(payload)
    if source in ("options", "backtest"):
        if source == "options":
            from .charges_integration import options_executions

            result = payload.pop("options_result", None)
            if not isinstance(result, dict):
                raise ValueError("Provide the Options Lab result")
            executions = options_executions(result)
        else:
            from .charges_integration import backtest_executions

            result = payload.pop("backtest_result", None)
            segment, symbol = payload.pop("segment", None), payload.pop("symbol", None)
            if not isinstance(result, dict) or not isinstance(segment, str) or not isinstance(symbol, str):
                raise ValueError("Provide the Backtest Lab result, segment and symbol")
            executions = backtest_executions(result, segment, symbol)
        if "executions" in payload or "execution_csv" in payload:
            raise ValueError("Use either strategy fills or an execution upload")
        payload["executions"] = executions
    elif "execution_csv" in payload:
        if "executions" in payload:
            raise ValueError("Provide exactly one execution source")
        payload["executions"] = _read_execution_csv(payload.pop("execution_csv"))
    from .indian_charges import calculate_charges

    response = calculate_charges(payload)
    return response


def charges_request(payload, source=None):
    try:
        return charges_backtest(payload, source)
    except (csv.Error, TypeError, KeyError) as error:
        raise ValueError(f"Invalid charges input: {error}") from None


def multi_timeframe_request(payload):
    """Validate the lab envelope before handing it to the offline engine."""
    from .multi_timeframe import run_multi_timeframe

    if (not isinstance(payload, dict) or payload.keys() != {"csv_text", "settings"}
            or not isinstance(payload["csv_text"], str)
            or not isinstance(payload["settings"], dict)):
        raise ValueError("Provide CSV text and a multi-timeframe settings object.")
    try:
        return run_multi_timeframe(payload["csv_text"], payload["settings"])
    except (csv.Error, RecursionError) as error:
        raise ValueError(f"Invalid multi-timeframe input: {error}") from None


def advanced_charts_request(payload):
    from .advanced_charts import run_advanced_charts

    if (not isinstance(payload, dict) or not {"csv_text", "settings"} <= payload.keys()
            or not payload.keys() <= {"csv_text", "settings", "premium_csv"}):
        raise ValueError("Provide CSV text, chart settings, and optional premiums CSV.")
    try:
        return run_advanced_charts(payload["csv_text"], payload["settings"], payload.get("premium_csv"))
    except (csv.Error, RecursionError) as error:
        raise ValueError(f"Invalid advanced charts input: {error}") from None


class DashboardHandler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(10)
        super().setup()

    def log_message(self, fmt, *args):
        pass  # Do not log upload content or user paths.

    def _send(self, status, mime, data):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, data):
        raw = json.dumps(data, allow_nan=False, separators=(",", ":")).encode("utf-8")
        self._send(status, "application/json; charset=utf-8", raw)

    def _local_request(self):
        port = self.server.server_address[1]
        host = self.headers.get("Host", "")
        origins = self.headers.get_all("Origin") or []
        if (self.headers.get_all("Host") != [host]
                or host not in {f"{HOST}:{port}", f"localhost:{port}"}
                or (origins and origins != [f"http://{host}"])
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            self._json(403, {"error": "Open the dashboard directly on this computer"})
            return False
        return True

    def do_GET(self):
        if not self._local_request():
            return
        if self.path == "/api/india/instruments":
            self._json(200, INSTRUMENTS)
            return
        asset = FILES.get(self.path.split("?", 1)[0])
        if asset is None:
            self._json(404, {"error": "Not found"})
            return
        path, mime = asset
        try:
            data = path.read_bytes()
        except OSError:
            self._json(404, {"error": "Dashboard resource is missing"})
            return
        self._send(200, mime, data)

    def do_POST(self):
        if not self._local_request():
            return
        if self.path not in ("/api/backtest", "/api/india/preview", "/api/options/backtest",
                             "/api/charges", "/api/options/charges", "/api/backtest/charges",
                             "/api/multi-timeframe", "/api/advanced-charts"):
            self._json(404, {"error": "Not found"})
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Use Content-Type: application/json")
            lengths = self.headers.get_all("Content-Length") or []
            if len(lengths) != 1 or self.headers.get("Transfer-Encoding") is not None:
                raise ValueError("Expected one bounded request body")
            if not lengths[0].isascii() or not lengths[0].isdigit():
                raise ValueError("Invalid Content-Length")
            length = int(lengths[0])
            limit = MAX_OPTIONS_BODY if (self.path == "/api/options/backtest" or "charges" in self.path) else MAX_BODY
            if self.path == "/api/advanced-charts":
                limit = MAX_ADVANCED_BODY
            if not 0 < length <= limit:
                raise ValueError(f"Request must be at most {limit // (1024 * 1024)} MiB")
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise ValueError("Incomplete request body")
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeError, json.JSONDecodeError, RecursionError):
                raise ValueError("Invalid JSON request") from None
            dispatch = {
                "/api/backtest": run_backtest,
                "/api/multi-timeframe": multi_timeframe_request,
                "/api/advanced-charts": advanced_charts_request,
                "/api/india/preview": india_preview,
                "/api/options/backtest": options_backtest,
                "/api/charges": charges_request,
                "/api/options/charges": lambda data: charges_request(data, "options"),
                "/api/backtest/charges": lambda data: charges_request(data, "backtest"),
            }
            result = dispatch[self.path](payload)
            self._json(200, result)
        except (ValueError, OverflowError, TimeoutError) as error:
            self._json(400, {"error": str(error) or "Invalid backtest request"})


def main():
    parser = argparse.ArgumentParser(description="Quantora local EMA backtest dashboard")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    with ThreadingHTTPServer((HOST, args.port), DashboardHandler) as server:
        print(f"Open http://{HOST}:{args.port}/ (Ctrl+C to stop)", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
