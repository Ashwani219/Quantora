"""Session-aware aggregation of open-labelled, single-instrument candles."""
import csv
import io
import re
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_DURATIONS = {
    "1m": 1, "2m": 2, "3m": 3, "5m": 5, "10m": 10, "15m": 15,
    "30m": 30, "1h": 60, "2h": 120, "4h": 240, "1d": None, "1w": None,
}
TIMEFRAMES = tuple(_DURATIONS)
_UTC = timezone.utc
_DAY = timedelta(days=1)
_OHLC = ("open", "high", "low", "close")


def _frame(value):
    if not isinstance(value, str):
        raise ValueError("Timeframe must be a string")
    value = value.strip().lower()
    value = {"daily": "1d", "weekly": "1w"}.get(value, value)
    if value not in _DURATIONS:
        raise ValueError(f"Unsupported timeframe: {value!r}")
    return value


def _clock(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{2}:[0-9]{2}", value):
        raise ValueError("Session times must use HH:MM")
    return time.fromisoformat(value)


def _localize(stamp, zone):
    # Round-trip both folds; do not silently choose one of two repeated hours.
    candidates = {
        aware.astimezone(_UTC)
        for fold in (0, 1)
        if (aware := stamp.replace(tzinfo=zone, fold=fold)).astimezone(_UTC)
        .astimezone(zone).replace(tzinfo=None) == stamp
    }
    if len(candidates) != 1:
        raise ValueError(f"Ambiguous or nonexistent local time: {stamp}")
    return candidates.pop()


def _display_time(stamp, zone):
    local = stamp.astimezone(zone)
    # Fixed-offset results still display the local clock, while normal
    # datetime comparison and subtraction stay chronological across DST.
    return local.replace(tzinfo=timezone(local.utcoffset()))


def _timestamp(value, zone):
    if isinstance(value, str):
        if re.fullmatch(r"[0-9]{10}|[0-9]{13}", value):
            return datetime.fromtimestamp(int(value) / (1000 if len(value) == 13 else 1), _UTC)
        if len(value) <= 10:
            raise ValueError("Expected a timestamp including time of day")
        value = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    if not isinstance(value, datetime):
        raise ValueError("Expected a datetime timestamp")
    return _localize(value, zone) if value.tzinfo is None else value.astimezone(_UTC)


class _Session:
    def __init__(self, settings):
        zone_name = settings.get("timezone", "Asia/Kolkata")
        try:
            self.zone = ZoneInfo(zone_name)
        except (ZoneInfoNotFoundError, TypeError, ValueError) as exc:
            if zone_name == "Asia/Kolkata":
                self.zone = timezone(timedelta(hours=5, minutes=30))
            elif zone_name == "UTC":
                self.zone = _UTC
            else:
                raise ValueError("Unknown timezone; use an IANA name such as Asia/Kolkata") from exc
        self.start = _clock(settings.get("session_open", "09:00"))
        self.stop = _clock(settings.get("session_close", "23:30"))
        self.overnight = self.stop <= self.start  # equal clocks describe a 24-hour session
        days = settings.get("session_weekdays", (0, 1, 2, 3, 4))
        if not isinstance(days, (tuple, list)) or not days or any(
            type(day) is not int or not 0 <= day <= 6 for day in days
        ):
            raise ValueError("session_weekdays must contain weekday numbers 0 (Monday) through 6 (Sunday)")
        self.days = set(days)
        self.frame = _frame(settings.get("source_timeframe", "1m"))
        if self.frame == "1w":
            raise ValueError("Weekly source candles are not supported; use intraday or daily data")
        minutes = _DURATIONS[self.frame]
        self.step = timedelta(minutes=minutes) if minutes else None

    def bounds(self, day):
        return (
            _localize(datetime.combine(day, self.start), self.zone),
            _localize(datetime.combine(day + (_DAY if self.overnight else timedelta()), self.stop), self.zone),
        )

    def locate(self, stamp):
        local = stamp.astimezone(self.zone)
        day = local.date()
        if self.overnight and local.time() < self.start:
            day -= _DAY
        if day.weekday() not in self.days:
            raise ValueError(f"Source timestamp falls outside a configured session: {local.isoformat()}")
        start, stop = self.bounds(day)
        if not start <= stamp < stop:
            raise ValueError(f"Source timestamp falls outside a configured session: {local.isoformat()}")
        if (self.step and (stamp - start) % self.step) or (not self.step and stamp != start):
            raise ValueError(f"Source timestamp is not aligned to the session open: {local.isoformat()}")
        return day, start, stop

    def close(self, stamp, stop):
        return min(stamp + self.step, stop) if self.step else stop


def parse_source_csv(csv_text, settings):
    """Read rows in strictly increasing order; timestamps label candle opens."""
    if not isinstance(csv_text, str):
        raise ValueError("Source CSV must be text")
    session = _Session(settings)
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff"), newline=""))
    if reader.fieldnames is None:
        raise ValueError("Missing CSV header")
    fields = [re.sub(r"[^a-z0-9]", "", name.lower()) for name in reader.fieldnames]
    if len(fields) != len(set(fields)):
        raise ValueError("Duplicate CSV column names")
    reader.fieldnames = fields
    stamp_key = next((key for key in ("timestamp", "datetime", "ts", "bartime") if key in fields), None)
    if not set(_OHLC).issubset(fields) or not (stamp_key or {"date", "time"}.issubset(fields) or "time" in fields or (session.frame == "1d" and "date" in fields)):
        raise ValueError("CSV requires timestamp (or date and time) and open, high, low, close columns")
    out = []
    previous = None
    for row in reader:
        try:
            if None in row:
                raise ValueError("Too many columns")
            raw_stamp = row[stamp_key] if stamp_key else " ".join(filter(None, (row.get("date"), row.get("time"))))
            if isinstance(raw_stamp, str):
                raw_stamp = raw_stamp.strip()
                if session.frame == "1d" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_stamp):
                    raw_stamp = datetime.combine(date.fromisoformat(raw_stamp), session.start)
            stamp = _timestamp(raw_stamp, session.zone)
            if previous is not None and stamp <= previous:
                raise ValueError("Duplicate or out-of-order source timestamp")
            _, _, stop = session.locate(stamp)
            prices = {key: float(row[key]) for key in _OHLC}
            o, h, low, c = (prices[key] for key in _OHLC)
            if not all(map(isfinite, (o, h, low, c))) or not low <= min(o, c) <= max(o, c) <= h:
                raise ValueError("Invalid OHLC values")
            candle = dict(
                open_time=_display_time(stamp, session.zone),
                close_time=_display_time(session.close(stamp, stop), session.zone),
                **prices,
            )
            if "volume" in fields and row["volume"] is None:
                raise ValueError("Missing volume column value")
            if (row.get("volume") or "").strip():
                volume = float(row["volume"])
                if not isfinite(volume) or volume < 0:
                    raise ValueError("Volume must be finite and nonnegative")
                candle["volume"] = volume
            out.append(candle)
            previous = stamp
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
    if not out:
        raise ValueError("Source CSV has no candles")
    return out


def resample(source, timeframe, settings):
    """Aggregate only fully observed buckets closed by the as-of timestamp.

    The last source open is the default as-of watermark; supply an explicit
    `as_of` datetime/ISO timestamp to certify the last source candle completed.
    Short session-end buckets are valid. Daily buckets require a full session;
    weekly buckets require all configured weekdays (no implicit holidays).
    """
    session = _Session(settings)
    timeframe = _frame(timeframe)
    target = _DURATIONS[timeframe]
    if target is not None and (
        session.step is None or timedelta(minutes=target) % session.step
    ):
        raise ValueError("Target timeframe must be at least the source timeframe and an exact multiple")
    delta = timedelta(minutes=target) if target else None
    groups = {}
    previous = None
    for row in source:
        stamp = _timestamp(row["open_time"], session.zone)
        if previous is not None and stamp <= previous:
            raise ValueError("Duplicate or out-of-order source timestamp")
        day, start, stop = session.locate(stamp)
        if timeframe == "1w":
            key = day - timedelta(days=day.weekday())
        elif delta:
            key = start + ((stamp - start) // delta) * delta
        else:
            key = start
        groups.setdefault(key, []).append((stamp, row, stop))
        previous = stamp
    if previous is None:
        return []
    raw_horizon = settings.get("as_of")
    horizon = previous if raw_horizon is None else _timestamp(raw_horizon, session.zone)

    def expected(start, end):
        step = session.step
        return (end - start + step - timedelta(microseconds=1)) // step if step else 1

    result = []
    for key, group in groups.items():
        if timeframe == "1w":
            day_bounds = [session.bounds(key + timedelta(days=day)) for day in sorted(session.days)]
            first, last = day_bounds[0][0], day_bounds[-1][1]
            count = sum(expected(start, end) for start, end in day_bounds)
        else:
            first = key
            last = min(first + delta, group[0][2]) if delta else group[0][2]
            count = expected(first, last)
        if last > horizon or len(group) != count:
            continue
        parts = [row for _, row, _ in group]
        aggregate = dict(
            open_time=_display_time(first, session.zone), close_time=_display_time(last, session.zone),
            open=parts[0]["open"], high=max(row["high"] for row in parts),
            low=min(row["low"] for row in parts), close=parts[-1]["close"],
        )
        if all("volume" in row for row in parts):
            aggregate["volume"] = sum(row["volume"] for row in parts)
        result.append(aggregate)
    return result
