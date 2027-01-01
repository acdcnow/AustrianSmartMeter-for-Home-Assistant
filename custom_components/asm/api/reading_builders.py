"""Shared builders for the normalized reading contract of portal clients.

The clients in this package return plain dictionaries that ``sensor.py`` and
``statistics.py`` read. This module keeps the shape of those dictionaries in
one place, so a portal only has to supply its timestamps and energy values.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

VIENNA = ZoneInfo("Europe/Vienna")
UTC = timezone.utc
STATISTIC_SOURCE = "asm"

INTERVAL_MINUTES = 15
_QUARTER = timedelta(minutes=INTERVAL_MINUTES)

# Settings shared by the regional portal clients: how many days a poll reads
# again, and how far back the first statistics import reaches.
HISTORY_NONE = "none"
HISTORY_MONTH = "month"
HISTORY_YEAR = "year"
HISTORY_MAXIMUM = "maximum"
HISTORY_CHOICES = (HISTORY_NONE, HISTORY_MONTH, HISTORY_YEAR, HISTORY_MAXIMUM)
DEFAULT_HISTORY = HISTORY_YEAR
DEFAULT_REREAD_DAYS = 4
MIN_REREAD_DAYS = 2
MAX_REREAD_DAYS = 14

_VALID_STATUSES = {"VALID", "OK", "MEASURED"}
_ESTIMATED_STATUSES = {"ESTIMATED", "CALCULATED", "ERROR", "STATUS_98"}


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def limit_reread_days(value: Any, default: int = DEFAULT_REREAD_DAYS) -> int:
    """Return a valid re-read window in days."""
    try:
        days = int(value)
    except (TypeError, ValueError):
        days = default
    return max(MIN_REREAD_DAYS, min(MAX_REREAD_DAYS, days))


def month_before(day: date) -> date:
    """Return the same day a month earlier, or the last day of a shorter month."""
    last_of_previous = day.replace(day=1) - timedelta(days=1)
    return last_of_previous.replace(day=min(day.day, last_of_previous.day))


def history_start_for(
    today: date,
    history: str | None,
    reread_days: Any,
    latest: date | None = None,
) -> date:
    """Return the first day the first statistics import should reach.

    ``latest`` is the portal's own history boundary. The result never lies
    before it and never lies after the days a poll reads again, so those days
    are always imported even with history ``none``.
    """
    days = limit_reread_days(reread_days)
    window = today - timedelta(days=days)
    if history == HISTORY_NONE:
        start = window
    elif history == HISTORY_MONTH:
        start = month_before(today)
    elif history == HISTORY_MAXIMUM:
        start = latest if latest is not None else _years_before(today, 3)
    else:
        start = _years_before(today, 1)
    if latest is not None:
        start = max(start, min(latest, today))
    return start


def normalise_metering_points(value: Any) -> tuple[str, ...]:
    """Return a configured metering-point selection as a normalised tuple.

    A comma-separated string or a list is accepted; an empty selection means
    every metering point of the account is read.
    """
    if isinstance(value, (list, tuple, set)):
        parts = [str(item) for item in value]
    else:
        parts = str(value or "").split(",")
    result: list[str] = []
    for part in parts:
        identifier = part.strip()
        if identifier and identifier.upper() not in {item.upper() for item in result}:
            result.append(identifier)
    return tuple(result)


def metering_point_selected(zaehlpunkt: str, selection: tuple[str, ...]) -> bool:
    """Return whether a metering point is part of a configured selection."""
    if not selection:
        return True
    wanted = str(zaehlpunkt).strip().upper()
    return any(wanted == item.upper() for item in selection)


def statistic_id(zaehlpunkt: str, register: str) -> str:
    """Return the id of a register's long-term statistic."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(zaehlpunkt).lower()).strip("_")
    return f"{STATISTIC_SOURCE}:{slug}_{register}"


def parse_timestamp(value: Any, *, default_tz: timezone | ZoneInfo = UTC) -> datetime | None:
    """Return a timezone-aware UTC datetime, or None if ``value`` is no timestamp."""
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        text = value.strip().replace("Z", "+00:00")
        try:
            moment = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=default_tz)
    return moment.astimezone(UTC)


def parse_day(value: Any) -> date | None:
    """Return a date from a date, datetime or ISO day string."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def local_midnight(day: date) -> datetime:
    """Return midnight of an Austrian day as a UTC datetime."""
    return datetime.combine(day, time.min, VIENNA).astimezone(UTC)


def day_end(day: date) -> datetime:
    """Return the UTC start of the day after ``day`` in Austria."""
    return local_midnight(day + timedelta(days=1))


def normalize_status(value: Any) -> str:
    """Return a status in the small vocabulary used by the sensors."""
    if value is None:
        return "VALID"
    text = str(value).strip().upper()
    if not text:
        return "VALID"
    if text in _VALID_STATUSES:
        return "VALID"
    if text in _ESTIMATED_STATUSES:
        return "ESTIMATED" if text in {"ESTIMATED", "CALCULATED"} else text
    return text


def _day_status(statuses: Iterable[str]) -> tuple[str, bool]:
    values = list(statuses)
    if all(value == "VALID" for value in values):
        return "VALID", True
    if any(value == "ESTIMATED" for value in values):
        return "ESTIMATED", False
    return "UNKNOWN", False


def _round(value: float) -> float:
    return round(float(value), 3)


def energy_to_wh(value: Any, unit: Any = None) -> float | None:
    """Convert an energy value to Wh; portals normally send kWh without a unit."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).replace(",", ".") if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    normal = str(unit or "kWh").strip().lower()
    if normal in {"wh", "wattstunde", "watt-hours"}:
        return number
    if normal in {"mwh", "megawattstunde"}:
        return number * 1_000_000
    if normal in {"gwh", "gigawattstunde"}:
        return number * 1_000_000_000
    return number * 1000


def _intervals_per_day(day: date, step: timedelta) -> int:
    return int((day_end(day) - local_midnight(day)) / step)


def daily_totals(
    points: list[tuple[datetime, float, str]], interval_minutes: int
) -> list[dict[str, Any]]:
    """Return the totals of the complete Austrian days among interval points."""
    step = timedelta(minutes=interval_minutes)
    days: dict[date, list[tuple[datetime, float, str]]] = {}
    for start, wh, status in points:
        local_day = start.astimezone(VIENNA).date()
        days.setdefault(local_day, []).append((start, wh, status))
    totals: list[dict[str, Any]] = []
    for day in sorted(days):
        of_day = days[day]
        if len(of_day) != _intervals_per_day(day, step):
            continue
        status, validated = _day_status(item[2] for item in of_day)
        totals.append(
            {
                "zeitpunkt": datetime.combine(day, time.min, VIENNA).isoformat(),
                "messwert": _round(sum(item[1] for item in of_day)),
                "status": status,
                "validated": validated,
                "intervals": len(of_day),
            }
        )
    return totals


def interval_reading(
    *,
    zaehlpunkt: str,
    meter_name: str,
    points: Iterable[tuple[datetime, float, str]],
    interval_minutes: int = INTERVAL_MINUTES,
    register: str = "consumption",
    obis: str | None = "1-1:1.9.0",
    name: str = "Energy Consumption Interval",
    label: str = "Consumption",
    history_start: date | str | None = None,
) -> dict[str, Any] | None:
    """Build a reading with quarter-hour/hour intervals and its long-term statistic."""
    step = timedelta(minutes=interval_minutes)
    merged: dict[datetime, tuple[datetime, float, str]] = {}
    for start, wh, status in points:
        if not isinstance(start, datetime) or not math.isfinite(wh):
            continue
        moment = start.astimezone(UTC)
        merged[moment] = (moment, float(wh), normalize_status(status))
    ordered = [merged[key] for key in sorted(merged)]
    if not ordered:
        return None

    messwerte = daily_totals(ordered, interval_minutes)
    if history_start is None:
        history_iso = None
    elif isinstance(history_start, date) and not isinstance(history_start, datetime):
        history_iso = history_start.isoformat()
    else:
        history_iso = str(history_start)

    newest = ordered[-1][0] + step
    value_type = "QUARTER_HOUR" if interval_minutes == 15 else "CONSUMPTION"
    reading: dict[str, Any] = {
        "name": name,
        "wertetyp": value_type,
        "einheit": "Wh",
        "statistic_id": statistic_id(zaehlpunkt, register),
        "statistic_name": f"{meter_name} {label}",
        "history_start": history_iso,
        "interval_minutes": interval_minutes,
        "data_until": newest.isoformat(),
        "messwerte": messwerte,
        "intervals": [
            {
                "start": start.isoformat(),
                "end": (start + step).isoformat(),
                "wh": _round(wh),
                "status": status,
            }
            for start, wh, status in ordered
        ],
    }
    if obis is not None:
        reading["obisCode"] = obis
    return reading


def daily_reading(
    *,
    zaehlpunkt: str,
    meter_name: str,
    points: Iterable[tuple[datetime, float, str]],
    obis: str = "1-1:1.9.0",
    name: str = "Energy Consumption Daily",
    history_start: date | str | None = None,
) -> dict[str, Any] | None:
    """Build a reading for a portal that only offers daily consumption values.

    Daily values cannot be split into complete hours without inventing a
    distribution, so the reading has no ``statistic_id`` and no intervals: the
    sensor shows the latest day's value, while the Energy dashboard needs
    quarter-hour values enabled in the portal.
    """
    merged: dict[datetime, tuple[datetime, float, str]] = {}
    for start, wh, status in points:
        if not isinstance(start, datetime) or not math.isfinite(wh):
            continue
        moment = start.astimezone(UTC)
        merged[moment] = (moment, float(wh), normalize_status(status))
    ordered = [merged[key] for key in sorted(merged)]
    if not ordered:
        return None

    messwerte = [
        {
            "zeitpunkt": start.isoformat(),
            "messwert": _round(wh),
            "status": status,
            "validated": status == "VALID",
        }
        for start, wh, status in ordered
    ]
    if history_start is None:
        history_iso = None
    elif isinstance(history_start, date) and not isinstance(history_start, datetime):
        history_iso = history_start.isoformat()
    else:
        history_iso = str(history_start)
    last_day = ordered[-1][0].astimezone(VIENNA).date()
    return {
        "obisCode": obis,
        "name": name,
        "wertetyp": "DAY",
        "einheit": "Wh",
        "history_start": history_iso,
        "data_until": day_end(last_day).isoformat(),
        "messwerte": messwerte,
    }


def point_from_mapping(item: Mapping[str, Any]) -> tuple[datetime, float, str] | None:
    """Return ``(start, Wh, status)`` from a common portal value dictionary."""
    if not isinstance(item, Mapping):
        return None
    start = parse_timestamp(
        item.get("datetime")
        or item.get("startTimestamp")
        or item.get("start")
        or item.get("from")
        or item.get("timestamp")
        or item.get("time")
        or item.get("zeitpunkt")
    )
    if start is None:
        return None
    wh = energy_to_wh(
        item.get("value", item.get("amount", item.get("wh", item.get("reading")))),
        item.get("unit"),
    )
    if wh is None:
        return None
    return start, wh, normalize_status(item.get("status") or item.get("readingState"))
