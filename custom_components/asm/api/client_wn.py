"""Wiener Netze API clients.

The portal client logs in to the smart meter web portal with the customer's
e-mail address and password. It reads cumulative meter readings, the portal's
quarter-hour ``bewegungsdaten``, daily fallback values and, for active energy
communities, the grid/community split. The optional official client uses the
Wiener Netze developer API with OAuth2 client credentials.

The portal endpoints are not officially documented. Response parsing is kept
tolerant and log messages name fields and status codes, never tokens, passwords,
customer numbers or metering point numbers in full.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import math
import os
import re
import time
from collections.abc import Mapping
from datetime import date, datetime, time as dt_time, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib import parse

import requests
from lxml import html

from . import constants as const
from .base import SmartmeterClient
from .errors import (
    SmartmeterConnectionError,
    SmartmeterError,
    SmartmeterLoginError,
    SmartmeterNotFoundError,
    SmartmeterQueryError,
    SmartmeterRateLimitError,
)
from .reading_builders import (
    DEFAULT_HISTORY,
    DEFAULT_REREAD_DAYS,
    HISTORY_CHOICES,
    VIENNA,
    UTC,
    daily_reading,
    day_end,
    history_start_for,
    interval_reading,
    limit_reread_days,
    local_midnight,
    metering_point_selected,
    normalize_status,
    normalise_metering_points,
    parse_day,
    parse_timestamp,
)

LOGGER = logging.getLogger(__name__)

USER_AGENT = "AustriaSmartmeter-HASS/1.6 (+https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant)"
REQUEST_TIMEOUT = 30
TOKEN_SAFETY_SECONDS = 30
CONFIG_TTL_SECONDS = 24 * 60 * 60
CONFIG_RETRY_SECONDS = 5 * 60
QUARTER = timedelta(minutes=15)
QUARTER_CHUNK_DAYS = 31
DAILY_CHUNK_DAYS = 366
METER_READ_LOOKBACK_DAYS = 60
HISTORY_MAX_YEARS = 3
BEWEGUNGSDATEN_ENDPOINT = "user/messwerte/bewegungsdaten"
ZAHLWERKE_ENDPOINT = "user/zaehlpunkte/{customer}/{zaehlpunkt}/zaehlwerke"

_VALUE_KEYS = ("wert", "messwert", "value")
_START_KEYS = ("zeitpunktVon", "zeitVon", "start", "startTimestamp", "from")
_END_KEYS = ("zeitpunktBis", "zeitBis", "end", "endTimestamp", "to")
_UNIT_KEYS = ("einheit", "unitOfMeasurement", "unit")
_ACTIVE_STATUSES = {"A", "AKTIV", "ACTIVE"}


def _now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(UTC)


def _today() -> date:
    """Return today in Vienna."""
    return datetime.now(VIENNA).date()


def _publication_close(day: date) -> datetime:
    """Return noon of a Vienna day as UTC, when the previous day is expected."""
    return datetime.combine(day, dt_time(12, 0), VIENNA).astimezone(UTC)


def _shift_years(value: date, years: int) -> date:
    """Return ``value`` shifted by ``years`` without needing python-dateutil."""
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _join_url(base: str, endpoint: str) -> str:
    """Join a base URL and an endpoint without dropping a version path part."""
    return f"{str(base).rstrip('/')}/{str(endpoint).lstrip('/')}"


def _utc_iso(moment: datetime) -> str:
    """Return a UTC timestamp in the millisecond form the portal uses."""
    moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _mask(value: Any) -> str:
    """Return a short loggable hint, never the full identifier."""
    text = str(value or "")
    return f"…{text[-4:]}" if len(text) > 4 else "…"


def _retry_after(headers: Any) -> float | None:
    """Return the pause an HTTP 429 response asks for, in seconds."""
    if not headers:
        return None
    value = None
    if isinstance(headers, Mapping):
        for key, item in headers.items():
            if str(key).lower() == "retry-after":
                value = item
                break
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if moment is None:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        seconds = (moment - _now()).total_seconds()
    return max(0.0, seconds)


def _problem_detail(response: Any) -> str:
    """Return a short error description from an API error response."""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        payload = None
    if isinstance(payload, Mapping):
        for key in ("detail", "details", "message", "error_description", "error", "title"):
            value = payload.get(key)
            if isinstance(value, (str, int, float)) and str(value).strip():
                return " ".join(str(value).split())[:200]
    return ""


def _app_config(session: requests.Session) -> dict[str, Any]:
    """Fetch the public portal app-config; an unavailable config is not fatal."""
    try:
        response = session.get(const.API_CONFIG_URL, timeout=REQUEST_TIMEOUT)
        if response.status_code == 200:
            payload = response.json()
            if isinstance(payload, dict):
                return payload
    except (requests.RequestException, ValueError, TypeError) as err:
        LOGGER.debug("Wiener Netze app configuration unavailable (%s)", type(err).__name__)
    return {}


def _keycloak_base(config: Mapping[str, Any]) -> tuple[str, str]:
    """Return the OpenID connect base URL and client id from app-config."""
    keycloak = config.get("keycloak") if isinstance(config, Mapping) else None
    if not isinstance(keycloak, Mapping):
        keycloak = {}
    url = str(keycloak.get("url") or "https://log.wien/auth").strip().rstrip("/")
    realm = str(keycloak.get("realm") or "logwien").strip()
    client_id = str(keycloak.get("clientId") or const.AUTH_CLIENT_ID).strip()
    if "/realms/" in url:
        base = url.rstrip("/") + "/"
    else:
        base = f"{url}/realms/{realm}/protocol/openid-connect/"
    if not base.endswith("/"):
        base += "/"
    return base, client_id


def _parse_html_form(
    content: Any, page_url: str | None
) -> tuple[str | None, dict[str, str], bool]:
    """Return the action, hidden fields and whether a password field exists."""
    try:
        tree = html.fromstring(content)
    except (ValueError, TypeError):
        return None, {}, False
    forms = tree.xpath("//form")
    if not forms:
        return None, {}, False
    form = None
    for candidate in forms:
        if candidate.xpath(".//input[@type='password']"):
            form = candidate
            break
    if form is None:
        for candidate in forms:
            if candidate.xpath(".//input[@name='username']"):
                form = candidate
                break
    if form is None:
        form = forms[0]
    action = form.get("action") or page_url or ""
    if page_url and action:
        action = parse.urljoin(page_url, action)
    fields: dict[str, str] = {}
    for element in form.xpath(".//input"):
        name = element.get("name")
        if not name:
            continue
        kind = str(element.get("type") or "text").strip().lower()
        if kind == "hidden":
            fields[name] = element.get("value") or ""
    has_password = bool(form.xpath(".//input[@type='password']"))
    return action or None, fields, has_password


def _has_login_error(content: Any) -> bool:
    """Return True when a Keycloak page shows a login error."""
    try:
        tree = html.fromstring(content)
    except (ValueError, TypeError):
        return False
    for expression in (
        "//*[contains(@class,'kc-feedback-text')]",
        "//*[contains(@class,'input-error')]",
        "//*[contains(@class,'alert-error')]",
        "//*[contains(@class,'pf-m-danger')]",
    ):
        for node in tree.xpath(expression):
            if " ".join(str(node.text_content() or "").split()):
                return True
    return False


def _extract_code(location: str) -> str | None:
    """Return an OAuth code from a redirect location, or raise on its error."""
    parsed = parse.urlparse(str(location))
    for section in (parsed.fragment, parsed.query):
        values = parse.parse_qs(section, keep_blank_values=True)
        if values.get("error"):
            error = str(values["error"][0] or "login_failed")
            raise SmartmeterLoginError(f"Wiener Netze login failed ({error[:80]}).")
        if values.get("code") and str(values["code"][0]).strip():
            return str(values["code"][0]).strip()
    return None


def _unit_factor(unit: Any) -> float | None:
    """Return the factor to Wh for a unit, or None when it is unknown."""
    normal = str(unit or "").strip().lower()
    if normal in {"wh", "wattstunde", "watt-hours", "watt hours", "watt hour"}:
        return 1.0
    if normal in {"kwh", "kilowattstunde", "kilowatt-hours", "kilowatt hours", "kilowatt hour"}:
        return 1000.0
    if normal in {"mwh", "megawattstunde", "megawatt hours", "megawatt hour"}:
        return 1_000_000.0
    if normal in {"gwh", "gigawattstunde", "gigawatt hours", "gigawatt hour"}:
        return 1_000_000_000.0
    return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).replace(",", ".") if isinstance(value, str) else value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _energy_to_wh(value: Any, unit: Any, *, default_unit: str = "kWh") -> tuple[float | None, str | None]:
    """Return (Wh, reason). ``reason`` names why a value was skipped."""
    number = _number(value)
    if number is None:
        return None, "no finite energy value"
    unit_text = str(unit or "").strip()
    factor = _unit_factor(unit_text or default_unit)
    if factor is None:
        return None, f"unknown unit {unit_text!r}"
    return number * factor, None


def _first_value(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = mapping.get(key)
        if value is not None and str(value).strip() != "":
            return value
    return None


def _find_series(node: Any, depth: int = 0) -> list[Mapping[str, Any]]:
    """Find a list of value dictionaries in a tolerant way."""
    if depth > 5 or node is None:
        return []
    if isinstance(node, list):
        mappings = [item for item in node if isinstance(item, Mapping)]
        if mappings and any(
            _first_value(item, _VALUE_KEYS) is not None
            and (_first_value(item, _START_KEYS) is not None or _first_value(item, _END_KEYS) is not None)
            for item in mappings
        ):
            return mappings
        for item in node:
            found = _find_series(item, depth + 1)
            if found:
                return found
        return []
    if isinstance(node, Mapping):
        for key in ("values", "messwerte", "data", "bewegungsdaten", "results", "items"):
            if key in node:
                found = _find_series(node.get(key), depth + 1)
                if found:
                    return found
        for value in node.values():
            if isinstance(value, (list, Mapping)):
                found = _find_series(value, depth + 1)
                if found:
                    return found
    return []


def _find_unit(node: Any, depth: int = 0) -> str | None:
    """Find the first non-empty unit field in a response."""
    if depth > 5 or node is None:
        return None
    if isinstance(node, Mapping):
        for key in _UNIT_KEYS:
            value = node.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        for value in node.values():
            if isinstance(value, (Mapping, list)):
                found = _find_unit(value, depth + 1)
                if found:
                    return found
    elif isinstance(node, list):
        for item in node:
            if isinstance(item, (Mapping, list)):
                found = _find_unit(item, depth + 1)
                if found:
                    return found
    return None


def _is_estimated(record: Mapping[str, Any]) -> bool:
    value = record.get("geschaetzt")
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "ja"}
    return bool(value)


def _series_points(
    payload: Any,
    *,
    daily: bool,
    default_unit: str = "kWh",
) -> tuple[list[tuple[datetime, float, str]], str | None]:
    """Return (points, unit-error) from a Bewegungsdaten or messwerte response."""
    records = _find_series(payload)
    if not records:
        return [], None
    fallback_unit = _find_unit(payload)
    points: dict[datetime, tuple[datetime, float, str]] = {}
    unit_error: str | None = None
    for record in records:
        start = parse_timestamp(_first_value(record, _START_KEYS))
        end = parse_timestamp(_first_value(record, _END_KEYS))
        if start is None and end is not None:
            if daily:
                start = local_midnight(end.astimezone(VIENNA).date())
            else:
                start = end - QUARTER
        if start is None:
            continue
        if daily:
            start = local_midnight(start.astimezone(VIENNA).date())
        record_unit = _first_value(record, _UNIT_KEYS)
        unit = record_unit or fallback_unit
        wh, reason = _energy_to_wh(
            _first_value(record, _VALUE_KEYS), unit, default_unit=default_unit
        )
        if wh is None:
            if reason and "unit" in reason:
                unit_error = reason
            continue
        status = "ESTIMATED" if _is_estimated(record) else normalize_status(
            record.get("qualitaet") or record.get("quality") or record.get("status")
        )
        moment = start.astimezone(UTC)
        points[moment] = (moment, wh, status)
    return [points[key] for key in sorted(points)], unit_error


def _series_directions(
    payload: Any,
    *,
    daily: bool,
    default_unit: str = "kWh",
) -> dict[str, list[tuple[datetime, float, str]]]:
    """Split a messwerte response by OBIS direction (consumption/feed-in)."""
    result: dict[str, list[tuple[datetime, float, str]]] = {}
    if not isinstance(payload, Mapping):
        return result
    zaehlwerke = payload.get("zaehlwerke")
    if not isinstance(zaehlwerke, list):
        return result
    for work in zaehlwerke:
        if not isinstance(work, Mapping):
            continue
        obis = str(work.get("obisCode") or work.get("obis") or "").strip()
        if ":2." in obis or obis.endswith(":2"):
            direction = "production"
        elif ":1." in obis or obis.endswith(":1"):
            direction = "consumption"
        else:
            continue
        unit = _first_value(work, _UNIT_KEYS)
        points, _reason = _series_points(
            {"messwerte": work.get("messwerte") or [], "einheit": unit},
            daily=daily,
            default_unit=default_unit,
        )
        if points:
            result.setdefault(direction, []).extend(points)
    for direction, points in list(result.items()):
        merged: dict[datetime, tuple[datetime, float, str]] = {}
        for start, wh, status in points:
            merged[start.astimezone(UTC)] = (start.astimezone(UTC), wh, status)
        result[direction] = [merged[key] for key in sorted(merged)]
    return result


def _profile_meta(payload: Any, today: date) -> dict[str, Any]:
    """Read available roles and active energy-community participation."""
    roles: set[str] = set()
    eeg_active = False

    def active_participation(item: Any) -> bool:
        if not isinstance(item, Mapping):
            return False
        status = str(item.get("status") or item.get("state") or "").strip().upper()
        if status and status not in _ACTIVE_STATUSES:
            return False
        if not status and item.get("aktiv") is not True:
            return False
        start = parse_day(
            item.get("dateFrom") or item.get("validFrom") or item.get("gueltigVon")
            or item.get("from")
        )
        end = parse_day(
            item.get("dateTo") or item.get("validTo") or item.get("gueltigBis")
            or item.get("to")
        )
        if start is not None and today < start:
            return False
        if end is not None and today > end:
            return False
        return True

    def walk(node: Any, depth: int = 0) -> None:
        nonlocal eeg_active
        if depth > 6 or node is None:
            return
        if isinstance(node, Mapping):
            for key in ("profileRole", "role"):
                value = node.get(key)
                if isinstance(value, str) and re.fullmatch(r"[A-Za-z]\d{3}", value.strip()):
                    roles.add(value.strip().upper())
            if "eagTeilnahmen" in node:
                value = node.get("eagTeilnahmen")
                items = value if isinstance(value, list) else [value]
                if any(active_participation(item) for item in items):
                    eeg_active = True
            for value in node.values():
                if isinstance(value, (Mapping, list)):
                    walk(value, depth + 1)
        elif isinstance(node, list):
            for item in node:
                if isinstance(item, (Mapping, list)):
                    walk(item, depth + 1)

    walk(payload)
    if roles & const.EEG_ROLES:
        eeg_active = True
    return {"roles": roles, "eeg_active": eeg_active}


def _direction_from_meta(meta: Mapping[str, Any], info: Mapping[str, Any]) -> str:
    roles = meta.get("roles") or set()
    has_consumption = any(str(role).startswith("V") for role in roles)
    has_production = any(str(role).startswith("E") for role in roles)
    if has_consumption and not has_production:
        return "consumption"
    if has_production and not has_consumption:
        return "production"
    anlage = info.get("anlage") if isinstance(info, Mapping) else None
    typ = str(
        (info.get("zaehlpunktAnlagentyp") if isinstance(info, Mapping) else "")
        or (anlage.get("typ") if isinstance(anlage, Mapping) else "")
        or ""
    ).upper()
    if "EINSPEIS" in typ or "FEED" in typ or typ in {"BEZUG", "PV", "PRODUCTION"}:
        return "production"
    return "consumption"


def _reading_days(readings: list[dict[str, Any]]) -> set[date]:
    """Return the local days covered by readings, for publication settling."""
    days: set[date] = set()
    for reading in readings:
        if not isinstance(reading, Mapping):
            continue
        intervals = reading.get("intervals")
        if isinstance(intervals, list):
            for interval in intervals:
                if not isinstance(interval, Mapping):
                    continue
                start = parse_timestamp(interval.get("start"))
                if start is not None:
                    days.add(start.astimezone(VIENNA).date())
        messwerte = reading.get("messwerte")
        if isinstance(messwerte, list):
            for item in messwerte:
                if not isinstance(item, Mapping):
                    continue
                moment = parse_timestamp(
                    _first_value(item, ("zeitpunkt", "zeitVon", "zeitBis", "date"))
                )
                if moment is not None:
                    days.add(moment.astimezone(VIENNA).date())
    return days


def _apply_settles_at(readings: list[dict[str, Any]], today: date) -> None:
    """Schedule one more poll at noon while yesterday is still missing."""
    now = _now()
    close = _publication_close(today)
    if now >= close:
        return
    if today - timedelta(days=1) in _reading_days(readings):
        return
    stamp = close.isoformat()
    for reading in readings:
        if isinstance(reading, dict):
            reading.setdefault("settles_at", stamp)


def _without_shadowed_cumulative(readings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop a cumulative reading whose OBIS is also emitted as a built reading.

    The sensor platform creates entities by OBIS code; a cumulative meter reading
    and an interval/daily reading with the same code in one poll would collide.
    """
    built_types = {"QUARTER_HOUR", "DAY", "CONSUMPTION"}
    built_obis = {
        reading.get("obisCode")
        for reading in readings
        if isinstance(reading, Mapping)
        and reading.get("obisCode")
        and (
            reading.get("statistic_id")
            or reading.get("wertetyp") in built_types
        )
    }
    if not built_obis:
        return readings
    return [
        reading
        for reading in readings
        if not (
            isinstance(reading, Mapping)
            and reading.get("obisCode") in built_obis
            and not reading.get("statistic_id")
            and reading.get("wertetyp") not in built_types
        )
    ]


def _date_chunks(first: date, last: date, days: int) -> list[tuple[date, date]]:
    chunks: list[tuple[date, date]] = []
    cursor = first
    while cursor <= last:
        chunk_last = min(cursor + timedelta(days=max(1, days) - 1), last)
        chunks.append((cursor, chunk_last))
        cursor = chunk_last + timedelta(days=1)
    return chunks


def _redact_response_payload(payload: Any) -> str:
    """Return only the field names of an unexpected payload for a log line."""
    if isinstance(payload, Mapping):
        return ", ".join(sorted({str(key) for key in payload})[:20])
    if isinstance(payload, list):
        return f"list[{len(payload)}]"
    return type(payload).__name__


class _PortalSessionMixin:
    """Shared timeout, retry and status handling for the Wiener Netze clients."""

    session: requests.Session

    def _map_status(
        self,
        response: requests.Response,
        label: str,
        *,
        login: bool = False,
    ) -> None:
        status = response.status_code
        if status == 429:
            raise SmartmeterRateLimitError(
                f"Wiener Netze refused {label} (HTTP 429, too many requests).",
                _retry_after(response.headers),
            )
        if status in (401, 403):
            raise SmartmeterLoginError(
                f"Wiener Netze rejected the login during {label} (HTTP {status})."
            )
        detail = _problem_detail(response)
        if status == 404:
            raise SmartmeterNotFoundError(
                f"Wiener Netze {label} was not found (HTTP 404)."
            )
        if status in (400, 422):
            suffix = f": {detail}" if detail else ""
            raise SmartmeterQueryError(
                f"Wiener Netze {label} was refused (HTTP {status}{suffix})."
            )
        if status >= 500:
            raise SmartmeterConnectionError(
                f"Wiener Netze {label} failed on the server (HTTP {status})."
            )
        if not 200 <= status < 300:
            suffix = f": {detail}" if detail else ""
            raise SmartmeterQueryError(
                f"Wiener Netze {label} answered HTTP {status}{suffix}."
            )


class WienerNetzeClient(_PortalSessionMixin, SmartmeterClient):
    """Client for the Wiener Netze smart meter portal."""

    history_months_per_read = 1
    history_reads_per_import = 4

    def __init__(
        self,
        username,
        password,
        *,
        reread_days=None,
        history=None,
        metering_points=None,
    ):
        super().__init__((username or "").strip(), password or "")
        self.reread_days = limit_reread_days(reread_days, DEFAULT_REREAD_DAYS)
        self.history = history if history in HISTORY_CHOICES else DEFAULT_HISTORY
        self.metering_points = normalise_metering_points(metering_points)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})

        self._access_token: str | None = None
        self._access_token_exp: float = 0.0
        self._refresh_token: str | None = None
        self._refresh_exp: float = 0.0
        self._code_verifier: str | None = None

        self._config: dict[str, Any] = {}
        self._config_monotonic: float | None = None
        self._config_retry_after: float = 0.0
        self._auth_base: str = const.AUTH_URL
        self._auth_client_id: str = const.AUTH_CLIENT_ID
        self._api_b2c_url: str = const.API_URL
        self._api_b2b_url: str = const.API_URL_B2B
        self._wnsm_url: str = const.API_URL_ALT.rstrip("/")
        self._b2c_key: str | None = None
        self._b2b_key: str | None = None

        self._contracts_cache: list[dict[str, Any]] | None = None
        self._contracts_day: date | None = None
        self._cumulative_fallback_day: date | None = None
        self._profiles: dict[tuple[str, str], tuple[date, dict[str, Any]]] = {}
        self._bewegungs_cache: dict[
            tuple[str, str, date, date],
            tuple[date, list[tuple[datetime, float, str]], datetime | None],
        ] = {}
        self._consumptions_cache: tuple[date, list[dict[str, Any]]] | None = None
        self._warned: set[tuple[Any, ...]] = set()
        LOGGER.debug("WienerNetzeClient initialised for %s", _mask(self.username))

    # -------------------------------------------------------------- session

    def _warn_once(self, key: tuple[Any, ...], message: str, *args: Any) -> None:
        if key in self._warned:
            LOGGER.debug(message, *args)
        else:
            self._warned.add(key)
            LOGGER.warning(message, *args)

    def _clear_tokens(self) -> None:
        self._access_token = None
        self._access_token_exp = 0.0
        self._refresh_token = None
        self._refresh_exp = 0.0
        self._code_verifier = None

    def _reset(self) -> None:
        """Reset tokens and cookies of the portal session."""
        LOGGER.debug("Resetting Wiener Netze session and tokens")
        try:
            self.session.cookies.clear()
        except Exception:  # noqa: BLE001 - a mock session may not support it
            pass
        self._clear_tokens()
        self._auth_base = const.AUTH_URL
        self._auth_client_id = const.AUTH_CLIENT_ID

    def is_login_expired(self) -> bool:
        """Return True when the access token is missing or about to expire."""
        return not self._access_token or time.monotonic() >= (
            self._access_token_exp - TOKEN_SAFETY_SECONDS
        )

    def is_logged_in(self) -> bool:
        return bool(self._access_token) and not self.is_login_expired()

    def generate_code_verifier(self) -> str:
        return base64.urlsafe_b64encode(os.urandom(32)).decode("utf-8").rstrip("=")

    def generate_code_challenge(self, code_verifier: str) -> str:
        challenge = hashlib.sha256(code_verifier.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(challenge).decode("utf-8").rstrip("=")

    def _load_config(self, *, force: bool = False) -> dict[str, Any]:
        """Load the public app-config, cached for a day."""
        now = time.monotonic()
        if (
            not force
            and self._config
            and self._config_monotonic is not None
            and now - self._config_monotonic < CONFIG_TTL_SECONDS
        ):
            return self._config
        if not force and now < self._config_retry_after:
            return self._config
        config = _app_config(self.session)
        if config:
            self._config = config
            self._config_monotonic = now
            self._apply_config(config)
            LOGGER.debug(
                "Wiener Netze app configuration loaded (%s)",
                ", ".join(sorted(str(key) for key in config)[:20]),
            )
        else:
            self._config_retry_after = now + CONFIG_RETRY_SECONDS
            LOGGER.debug("Wiener Netze app configuration unavailable; using defaults")
        return self._config

    def _apply_config(self, config: Mapping[str, Any]) -> None:
        self._auth_base, self._auth_client_id = _keycloak_base(config)
        self._api_b2c_url = str(config.get("b2cApiUrl") or const.API_URL).strip()
        self._api_b2b_url = str(config.get("b2bApiUrl") or const.API_URL_B2B).strip()
        self._wnsm_url = str(config.get("wnsmApiUrl") or const.API_URL_ALT).strip().rstrip("/")
        self._b2c_key = str(config.get("b2cApiKey") or "").strip() or None
        self._b2b_key = str(config.get("b2bApiKey") or "").strip() or None

    def _auth_endpoint(self, endpoint: str) -> str:
        return _join_url(self._auth_base, endpoint)

    def login(self):
        """Log in to the portal, refreshing a token when possible."""
        if self.is_logged_in():
            return self
        if self._refresh_token and time.monotonic() < self._refresh_exp - TOKEN_SAFETY_SECONDS:
            try:
                self._refresh_access_token()
                return self
            except SmartmeterLoginError:
                LOGGER.debug("Wiener Netze token refresh was rejected; logging in again")
                self._clear_tokens()
        self._perform_full_login()
        return self

    def _refresh_access_token(self) -> None:
        if not self._refresh_token:
            raise SmartmeterLoginError("Wiener Netze has no refresh token.")
        old_refresh = (self._refresh_token, self._refresh_exp)
        self._token_request(
            {
                "grant_type": "refresh_token",
                "client_id": self._auth_client_id,
                "refresh_token": self._refresh_token,
            },
            previous_refresh=old_refresh,
        )

    def _token_request(
        self,
        data: dict[str, Any],
        *,
        previous_refresh: tuple[str | None, float] | None = None,
    ) -> None:
        url = self._auth_endpoint("token")
        try:
            response = self.session.post(url, data=data, timeout=REQUEST_TIMEOUT)
        except requests.exceptions.Timeout as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze token service timed out after {REQUEST_TIMEOUT} seconds."
            ) from err
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze token service could not be reached ({type(err).__name__})."
            ) from err
        if response.status_code != 200:
            if response.status_code == 429:
                self._map_status(response, "token service", login=True)
            if response.status_code in (400, 401, 403):
                raise SmartmeterLoginError(
                    f"Wiener Netze token request was rejected (HTTP {response.status_code})."
                )
            self._map_status(response, "token service", login=True)
        try:
            tokens = response.json()
        except (ValueError, TypeError) as err:
            raise SmartmeterLoginError("Wiener Netze token service returned no JSON.") from err
        if not isinstance(tokens, Mapping) or not tokens.get("access_token"):
            raise SmartmeterLoginError("Wiener Netze token service returned no access token.")
        token_type = str(tokens.get("token_type") or "Bearer").strip().lower()
        if token_type != "bearer":
            raise SmartmeterLoginError("Wiener Netze token service returned an unsupported token type.")
        self._access_token = str(tokens["access_token"])
        expires_in = _number(tokens.get("expires_in"))
        self._access_token_exp = time.monotonic() + (expires_in if expires_in and expires_in > 0 else 300)
        new_refresh = tokens.get("refresh_token")
        if new_refresh:
            self._refresh_token = str(new_refresh)
            refresh_expires = _number(tokens.get("refresh_expires_in"))
            self._refresh_exp = time.monotonic() + (
                refresh_expires if refresh_expires and refresh_expires > 0 else 1800
            )
        elif previous_refresh is not None:
            self._refresh_token, self._refresh_exp = previous_refresh
        LOGGER.debug("Wiener Netze access token obtained (expires in %.0f s)", expires_in or 300)

    def _perform_full_login(self) -> None:
        if not self.username or not self.password:
            raise SmartmeterLoginError(
                "Wiener Netze needs the e-mail address and password of the smart meter portal."
            )
        self._load_config()
        self._clear_tokens()
        try:
            self.session.cookies.clear()
        except Exception:  # noqa: BLE001
            pass

        verifier = self.generate_code_verifier()
        self._code_verifier = verifier
        challenge = self.generate_code_challenge(verifier)
        state = self.generate_code_verifier()
        params = {
            "client_id": self._auth_client_id,
            "redirect_uri": const.REDIRECT_URI,
            "response_mode": "fragment",
            "response_type": "code",
            "scope": "openid",
            "nonce": state,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        login_url = self._auth_endpoint("auth") + "?" + parse.urlencode(params)
        try:
            response = self.session.get(login_url, timeout=REQUEST_TIMEOUT)
        except requests.exceptions.Timeout as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze login page timed out after {REQUEST_TIMEOUT} seconds."
            ) from err
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze login page could not be reached ({type(err).__name__})."
            ) from err
        if response.status_code != 200:
            self._map_status(response, "login page", login=True)
        page_url = getattr(response, "url", None) or login_url
        action, fields, has_password = _parse_html_form(response.content, page_url)
        if not action:
            raise SmartmeterConnectionError("Wiener Netze login page contained no login form.")

        if not has_password:
            post_data = {**fields, "username": self.username, "login": " "}
            try:
                response = self.session.post(
                    action, data=post_data, timeout=REQUEST_TIMEOUT, allow_redirects=True
                )
            except requests.exceptions.RequestException as err:
                raise SmartmeterConnectionError(
                    f"Wiener Netze login step could not be completed ({type(err).__name__})."
                ) from err
            if response.status_code != 200:
                self._map_status(response, "login page", login=True)
            if _has_login_error(response.content):
                raise SmartmeterLoginError(
                    "Wiener Netze login failed. Check e-mail address and password."
                )
            page_url = getattr(response, "url", None) or action
            action, fields, has_password = _parse_html_form(response.content, page_url)
            if not action or not has_password:
                raise SmartmeterLoginError(
                    "Wiener Netze login failed. Check e-mail address and password."
                )

        post_data = {**fields, "username": self.username, "password": self.password}
        try:
            response = self.session.post(
                action, data=post_data, timeout=REQUEST_TIMEOUT, allow_redirects=False
            )
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze login step could not be completed ({type(err).__name__})."
            ) from err

        location: str | None = None
        if response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location") or response.headers.get("location")
        elif response.status_code == 200:
            if _has_login_error(response.content):
                raise SmartmeterLoginError(
                    "Wiener Netze login failed. Check e-mail address and password."
                )
            raise SmartmeterLoginError("Wiener Netze login failed. No login code found.")
        else:
            if _has_login_error(response.content):
                raise SmartmeterLoginError(
                    "Wiener Netze login failed. Check e-mail address and password."
                )
            self._map_status(response, "login", login=True)

        code = self._resolve_code(location, action)
        self._token_request(
            {
                "grant_type": "authorization_code",
                "client_id": self._auth_client_id,
                "redirect_uri": const.REDIRECT_URI,
                "code": code,
                "code_verifier": verifier,
            }
        )
        self._load_config(force=not bool(self._config))

    def _resolve_code(self, location: str | None, page_url: str) -> str:
        hops = 0
        while location and hops <= 3:
            code = _extract_code(location)
            if code:
                return code
            next_url = parse.urljoin(page_url, location)
            if not next_url.startswith(self._auth_base):
                break
            try:
                response = self.session.get(
                    next_url, timeout=REQUEST_TIMEOUT, allow_redirects=False
                )
            except requests.exceptions.RequestException as err:
                raise SmartmeterConnectionError(
                    f"Wiener Netze login redirect could not be followed ({type(err).__name__})."
                ) from err
            if response.status_code not in (301, 302, 303, 307, 308):
                if _has_login_error(response.content):
                    raise SmartmeterLoginError(
                        "Wiener Netze login failed. Check e-mail address and password."
                    )
                break
            location = response.headers.get("Location") or response.headers.get("location")
            page_url = next_url
            hops += 1
        raise SmartmeterLoginError("Wiener Netze login failed. No login code found.")

    def _ensure_token(self) -> None:
        if self.is_login_expired():
            self.login()

    # ----------------------------------------------------------------- http

    def _ensure_api_config(self, *, force: bool = False) -> None:
        if force or not (self._api_b2c_url and (self._b2c_key or self._b2b_key)):
            self._load_config(force=force)

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        label: str,
        auth: bool = True,
        retry: bool = True,
    ) -> Any:
        if auth:
            self._ensure_token()
        request_headers = {"Accept": "application/json"}
        if headers:
            request_headers.update({str(key): str(value) for key, value in headers.items()})
        if auth and self._access_token:
            request_headers["Authorization"] = f"Bearer {self._access_token}"
        try:
            if str(method).upper() == "GET":
                response = self.session.get(
                    url, params=params, headers=request_headers, timeout=REQUEST_TIMEOUT
                )
            else:
                response = self.session.request(
                    method, url, params=params, headers=request_headers, timeout=REQUEST_TIMEOUT
                )
        except requests.exceptions.Timeout as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze {label} timed out after {REQUEST_TIMEOUT} seconds."
            ) from err
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze {label} could not be reached ({type(err).__name__})."
            ) from err

        if response.status_code in (401, 403) and auth and retry:
            LOGGER.debug(
                "Wiener Netze %s answered HTTP %d; refreshing login once",
                label,
                response.status_code,
            )
            self._access_token = None
            self._access_token_exp = 0.0
            self._ensure_api_config(force=True)
            try:
                self.login()
            except SmartmeterLoginError:
                raise
            return self._request_json(
                method,
                url,
                params=params,
                headers=headers,
                label=label,
                auth=auth,
                retry=False,
            )
        if response.status_code != 200:
            self._map_status(response, label)
        try:
            return response.json()
        except (ValueError, TypeError) as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze {label} returned no JSON (HTTP {response.status_code})."
            ) from err

    def _call_api(
        self,
        endpoint: str,
        base_url: str | None = None,
        query: Mapping[str, Any] | None = None,
        extra_headers: Mapping[str, str] | None = None,
        *,
        label: str | None = None,
    ) -> Any:
        base = base_url or self._api_b2c_url or const.API_URL
        if base_url is None:
            self._ensure_api_config()
            base = self._api_b2c_url or const.API_URL
        elif base_url.startswith(self._wnsm_url):
            self._ensure_api_config()
            base = self._wnsm_url
        elif base_url.startswith(self._api_b2b_url):
            self._ensure_api_config()
            base = self._api_b2b_url
        is_b2b = base.startswith(self._api_b2b_url)
        if is_b2b and not self._b2b_key:
            self._ensure_api_config()
        key = self._b2b_key if is_b2b else self._b2c_key
        headers: dict[str, str] = {}
        if key:
            headers["X-Gateway-APIKey"] = key
        if extra_headers:
            headers.update({str(k): str(v) for k, v in extra_headers.items()})
        return self._request_json(
            "GET",
            _join_url(base, endpoint),
            params=query,
            headers=headers,
            label=label or endpoint.rsplit("/", 1)[-1],
        )

    # ----------------------------------------------------- contracts/points

    def _contracts(self, *, force: bool = False) -> list[dict[str, Any]]:
        if (
            not force
            and self._contracts_cache is not None
            and self._contracts_day == _today()
        ):
            return self._contracts_cache
        payload = self._call_api("zaehlpunkte", label="zaehlpunkte")
        if isinstance(payload, Mapping):
            for key in ("zaehlpunkte", "contracts"):
                value = payload.get(key)
                if isinstance(value, list):
                    payload = value
                    break
            else:
                payload = [payload]
        if not isinstance(payload, list):
            raise SmartmeterQueryError(
                "Wiener Netze zaehlpunkte returned an unexpected response (fields: "
                f"{_redact_response_payload(payload)})."
            )
        contracts = [item for item in payload if isinstance(item, Mapping)]
        self._contracts_cache = [dict(item) for item in contracts]
        self._contracts_day = _today()
        return self._contracts_cache

    @staticmethod
    def _point_active(point: Mapping[str, Any], contract: Mapping[str, Any]) -> bool:
        for source in (point, contract):
            value = source.get("isActive")
            if isinstance(value, bool):
                return value
            if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
                return value.strip().lower() == "true"
        return True

    @staticmethod
    def _normalise_point(
        point: Mapping[str, Any], customer_id: str | None
    ) -> dict[str, Any]:
        info = dict(point)
        number = str(info.get("zaehlpunktnummer") or info.get("zaehlpunkt") or "").strip()
        if number:
            info["zaehlpunktnummer"] = number
        name = (
            info.get("zaehlpunktName")
            or info.get("customLabel")
            or info.get("zaehlpunktname")
            or info.get("name")
        )
        if isinstance(name, str) and name.strip():
            info["zaehlpunktName"] = name.strip()
        anlage = info.get("anlage") if isinstance(info.get("anlage"), Mapping) else {}
        if not info.get("zaehlpunktAnlagentyp"):
            typ = info.get("zaehlpunktAnlagentyp") or anlage.get("typ") or info.get("typ")
            if isinstance(typ, str) and typ.strip():
                info["zaehlpunktAnlagentyp"] = typ.strip()
        if customer_id and not info.get("geschaeftspartner"):
            info["geschaeftspartner"] = str(customer_id)
        if not info.get("device_model"):
            status = None
            idex = info.get("idexStatus")
            if isinstance(idex, Mapping):
                granularity = idex.get("granularity")
                if isinstance(granularity, Mapping):
                    status = granularity.get("status")
            info["device_model"] = (
                f"Wiener Netze smart meter ({status})"
                if status
                else "Wiener Netze smart meter"
            )
        return info

    @staticmethod
    def _build_points(
        raw_contracts: list[dict[str, Any]],
    ) -> tuple[dict[str, dict[str, Any]], dict[str, str], dict[str, bool]]:
        points: dict[str, dict[str, Any]] = {}
        customers: dict[str, str] = {}
        active: dict[str, bool] = {}

        def customer_of(contract: Mapping[str, Any]) -> str | None:
            value = (
                contract.get("geschaeftspartner")
                or contract.get("customerId")
                or contract.get("geschaeftspartnerNummer")
                or contract.get("partnerId")
            )
            return str(value).strip() if value is not None and str(value).strip() else None

        for contract in raw_contracts:
            if not isinstance(contract, Mapping):
                continue
            customer = customer_of(contract)
            for point in contract.get("zaehlpunkte") or []:
                if not isinstance(point, Mapping):
                    continue
                number = str(
                    point.get("zaehlpunktnummer") or point.get("zaehlpunkt") or ""
                ).strip()
                if not number:
                    continue
                info = WienerNetzeClient._normalise_point(point, customer)
                is_active = WienerNetzeClient._point_active(point, contract)
                if number not in points:
                    points[number] = info
                    customers[number] = customer or ""
                    active[number] = is_active
                elif is_active and not active[number]:
                    points[number] = info
                    customers[number] = customer or ""
                    active[number] = is_active
        return points, customers, active

    def _lookup_point(
        self, zaehlpunktnummer: str, *, load: bool = True
    ) -> tuple[str | None, dict[str, Any] | None, bool]:
        raw = self._contracts() if load else (self._contracts_cache or [])
        points, customers, active = self._build_points(raw)
        wanted = str(zaehlpunktnummer or "").strip().upper()
        for number, info in points.items():
            if number.upper() == wanted:
                return customers.get(number), info, active.get(number, True)
        return None, None, False

    def metering_points_to_read(self) -> list[str]:
        """Return metering points selected by the user or all active ones."""
        if self.metering_points:
            return list(self.metering_points)
        if self._contracts_cache is None:
            return []
        points, _customers, active = self._build_points(self._contracts_cache)
        return [number for number in points if active.get(number, True)]

    def describe_metering_points(self) -> dict[str, dict[str, Any]]:
        """Return cached metering points without sending a request."""
        if self._contracts_cache is None:
            return {}
        points, _customers, _active = self._build_points(self._contracts_cache)
        return {number: dict(info) for number, info in points.items()}

    def zaehlpunkte(self) -> list[dict[str, Any]]:
        raw = self._contracts()
        points, customers, active = self._build_points(raw)
        chosen: list[str] = []
        for number in points:
            if self.metering_points:
                if metering_point_selected(number, self.metering_points):
                    chosen.append(number)
            elif active.get(number, True):
                chosen.append(number)
        if not chosen:
            if self.metering_points:
                self._warn_once(
                    ("missing-points", tuple(self.metering_points)),
                    "Wiener Netze: none of the configured metering points (%s) are in the account",
                    ", ".join(_mask(item) for item in self.metering_points),
                )
            return []
        grouped: dict[str, list[dict[str, Any]]] = {}
        for number in chosen:
            customer = customers.get(number, "")
            grouped.setdefault(customer, []).append(dict(points[number]))
        return [
            {"geschaeftspartner": customer, "zaehlpunkte": items}
            for customer, items in grouped.items()
        ]

    # -------------------------------------------------------------- readings

    def _meter_readings(
        self,
        customer_id: str,
        zaehlpunkt: str,
        first: date,
        last: date,
    ) -> list[dict[str, Any]]:
        if first > last:
            return []
        query = {
            "datumVon": first.isoformat(),
            "datumBis": last.isoformat(),
            "wertetyp": "METER_READ",
        }
        payload = self._call_api(
            f"zaehlpunkte/{parse.quote(customer_id)}/{parse.quote(zaehlpunkt)}/messwerte",
            base_url=self._api_b2b_url,
            query=query,
            extra_headers={"Accept": "application/json"},
            label="meter readings",
        )
        if not isinstance(payload, Mapping):
            raise SmartmeterQueryError(
                "Wiener Netze meter readings returned an unexpected response (fields: "
                f"{_redact_response_payload(payload)})."
            )
        returned = payload.get("zaehlpunkt")
        if isinstance(returned, Mapping):
            returned = returned.get("zaehlpunktnummer")
        if returned is not None and str(returned).strip():
            if str(returned).strip().upper() != zaehlpunkt.strip().upper():
                raise SmartmeterQueryError(
                    "Wiener Netze meter readings answered for another metering point."
                )
        zaehlwerke = payload.get("zaehlwerke")
        if not isinstance(zaehlwerke, list):
            raise SmartmeterQueryError(
                "Wiener Netze meter readings contained no zaehlwerke (fields: "
                f"{_redact_response_payload(payload)})."
            )
        valid: list[dict[str, Any]] = []
        for work in zaehlwerke:
            if not isinstance(work, Mapping):
                continue
            obis = str(work.get("obisCode") or work.get("obis") or "").strip()
            if obis not in const.VALID_OBIS_CODES:
                continue
            messwerte = work.get("messwerte")
            if not isinstance(messwerte, list) or not messwerte:
                continue
            entry = dict(work)
            entry["obisCode"] = obis
            cleaned: list[dict[str, Any]] = []
            newest: datetime | None = None
            for item in messwerte:
                if not isinstance(item, Mapping):
                    continue
                cleaned.append(dict(item))
                moment = parse_timestamp(
                    _first_value(item, ("zeitBis", "zeitVon", "zeitpunkt", "date"))
                )
                if moment is not None and (newest is None or moment > newest):
                    newest = moment
            if not cleaned:
                continue
            entry["messwerte"] = cleaned
            if newest is not None:
                entry["data_until"] = newest.isoformat()
            valid.append(entry)
        return valid

    def _cumulative_readings(
        self, customer_id: str, zaehlpunkt: str, first: date, last: date
    ) -> list[dict[str, Any]]:
        today = _today()
        start = min(first, today - timedelta(days=METER_READ_LOOKBACK_DAYS))
        earliest = _years_before(today, HISTORY_MAX_YEARS)
        try:
            readings = self._meter_readings(customer_id, zaehlpunkt, start, last)
            if (
                not readings
                and start > earliest
                and self._cumulative_fallback_day != today
            ):
                self._cumulative_fallback_day = today
                readings = self._meter_readings(customer_id, zaehlpunkt, earliest, last)
        except (SmartmeterLoginError, SmartmeterRateLimitError):
            raise
        except SmartmeterError as err:
            LOGGER.debug(
                "Wiener Netze: meter readings for %s unavailable: %s",
                _mask(zaehlpunkt),
                err,
            )
            return []
        return readings

    def _profiles_for(self, customer_id: str, zaehlpunkt: str) -> dict[str, Any]:
        key = (str(customer_id), str(zaehlpunkt))
        today = _today()
        cached = self._profiles.get(key)
        if cached is not None and cached[0] == today:
            return cached[1]
        endpoint = ZAHLWERKE_ENDPOINT.format(
            customer=parse.quote(str(customer_id)),
            zaehlpunkt=parse.quote(str(zaehlpunkt)),
        )
        try:
            payload = self._call_api(
                endpoint, base_url=self._wnsm_url, label="zaehlwerke"
            )
        except (SmartmeterLoginError, SmartmeterRateLimitError):
            raise
        except SmartmeterError as err:
            LOGGER.debug(
                "Wiener Netze: metering profiles for %s unavailable: %s",
                _mask(zaehlpunkt),
                err,
            )
            result = {"roles": set(), "eeg_active": False}
        else:
            result = _profile_meta(payload, today)
            LOGGER.debug(
                "Wiener Netze: %s has roles %s (energy community active: %s)",
                _mask(zaehlpunkt),
                ",".join(sorted(result["roles"])) or "none",
                result["eeg_active"],
            )
        self._profiles[key] = (today, result)
        return result

    def _bewegungsdaten_request(
        self, customer_id: str, zaehlpunkt: str, role: str, first: date, last: date
    ) -> Any:
        start = local_midnight(first)
        end = day_end(last) - timedelta(milliseconds=1)
        params = {
            "geschaeftspartner": customer_id,
            "zaehlpunktnummer": zaehlpunkt,
            "rolle": role,
            "zeitpunktVon": _utc_iso(start),
            "zeitpunktBis": _utc_iso(end),
            "aggregat": "NONE",
            "wandler": "false",
        }
        bases = [self._wnsm_url]
        b2c = (self._api_b2c_url or const.API_URL).rstrip("/")
        if b2c not in bases:
            bases.append(b2c)
        last_error: Exception | None = None
        for base in bases:
            try:
                return self._call_api(
                    BEWEGUNGSDATEN_ENDPOINT,
                    base_url=base,
                    query=params,
                    label="bewegungsdaten",
                )
            except SmartmeterNotFoundError as err:
                last_error = err
                continue
        if last_error is not None:
            raise last_error
        return {}

    def _bewegungsdaten(
        self,
        customer_id: str,
        zaehlpunkt: str,
        role: str,
        first: date,
        last: date,
        *,
        cache: bool,
    ) -> list[tuple[datetime, float, str]]:
        if first > last:
            return []
        daily = role in {const.ROLE_CONSUMPTION_DAILY, const.ROLE_FEEDING_DAILY}
        chunk_days = DAILY_CHUNK_DAYS if daily else QUARTER_CHUNK_DAYS
        points: list[tuple[datetime, float, str]] = []
        for chunk_first, chunk_last in _date_chunks(first, last, chunk_days):
            points.extend(
                self._bewegungsdaten_chunk(
                    customer_id,
                    zaehlpunkt,
                    role,
                    chunk_first,
                    chunk_last,
                    cache=cache,
                    daily=daily,
                )
            )
        return points

    def _bewegungsdaten_chunk(
        self,
        customer_id: str,
        zaehlpunkt: str,
        role: str,
        first: date,
        last: date,
        *,
        cache: bool,
        daily: bool,
    ) -> list[tuple[datetime, float, str]]:
        today = _today()
        key = (str(zaehlpunkt), str(role), first, last)
        cached = self._bewegungs_cache.get(key)
        if cache and cached is not None and cached[0] == today:
            if cached[2] is None or _now() < cached[2]:
                return list(cached[1])
        payload = self._bewegungsdaten_request(
            customer_id, zaehlpunkt, role, first, last
        )
        points, unit_error = _series_points(payload, daily=daily)
        if unit_error:
            self._warn_once(
                ("unit", role, unit_error),
                "Wiener Netze: bewegungsdaten role %s of %s was skipped (%s)",
                role,
                _mask(zaehlpunkt),
                unit_error,
            )
        if not points:
            LOGGER.debug(
                "Wiener Netze: no bewegungsdaten of %s for role %s (%s..%s)",
                _mask(zaehlpunkt),
                role,
                first,
                last,
            )
        if cache:
            recheck: datetime | None = None
            covered = {item[0].astimezone(VIENNA).date() for item in points}
            if last >= today - timedelta(days=1) and today - timedelta(days=1) not in covered:
                close = _publication_close(today)
                if _now() < close:
                    recheck = close
            self._bewegungs_cache[key] = (today, list(points), recheck)
        return points

    def _eeg_readings(
        self,
        customer_id: str,
        zaehlpunkt: str,
        direction: str,
        total_points: list[tuple[datetime, float, str]],
        first: date,
        last: date,
        history_start: date,
        meter_name: str,
        *,
        cache: bool,
    ) -> list[dict[str, Any]]:
        production = direction == "production"
        grid_role = const.ROLE_GRID_FEEDING if production else const.ROLE_GRID_CONSUMPTION
        try:
            grid_points = self._bewegungsdaten(
                customer_id,
                zaehlpunkt,
                grid_role,
                first,
                last,
                cache=cache,
            )
        except (SmartmeterLoginError, SmartmeterRateLimitError):
            raise
        except SmartmeterError as err:
            LOGGER.debug(
                "Wiener Netze: energy-community grid values of %s unavailable: %s",
                _mask(zaehlpunkt),
                err,
            )
            return []
        if not grid_points:
            self._warn_once(
                ("eeg-grid-empty", _today(), zaehlpunkt, grid_role),
                "Wiener Netze: active energy community of %s has no grid values (%s)",
                _mask(zaehlpunkt),
                grid_role,
            )
            return []
        readings: list[dict[str, Any]] = []
        if production:
            grid_register = "production_grid"
            grid_name = "Energy Production Grid"
            grid_label = "Grid Feed-in"
            eeg_register = "production_eeg"
            eeg_name = "Energy Production Energy Community"
            eeg_label = "Energy Community Feed-in"
        else:
            grid_register = "grid"
            grid_name = "Energy Consumption Grid"
            grid_label = "Grid Consumption"
            eeg_register = "eeg"
            eeg_name = "Energy Consumption Energy Community"
            eeg_label = "Energy Community Consumption"
        grid_reading = interval_reading(
            zaehlpunkt=zaehlpunkt,
            meter_name=meter_name,
            points=grid_points,
            interval_minutes=15,
            register=grid_register,
            obis=None,
            name=grid_name,
            label=grid_label,
            history_start=history_start,
        )
        if grid_reading:
            readings.append(grid_reading)
        total_by_start = {
            start.astimezone(UTC): (wh, status) for start, wh, status in total_points
        }
        grid_by_start = {
            start.astimezone(UTC): (wh, status) for start, wh, status in grid_points
        }
        share_points: list[tuple[datetime, float, str]] = []
        for moment in sorted(set(total_by_start) & set(grid_by_start)):
            total_wh, total_status = total_by_start[moment]
            grid_wh, grid_status = grid_by_start[moment]
            share = max(total_wh - grid_wh, 0.0)
            if total_status == grid_status == "VALID":
                status = "VALID"
            elif "ESTIMATED" in {total_status, grid_status}:
                status = "ESTIMATED"
            else:
                status = "UNKNOWN"
            share_points.append((moment, share, status))
        if share_points:
            eeg_reading = interval_reading(
                zaehlpunkt=zaehlpunkt,
                meter_name=meter_name,
                points=share_points,
                interval_minutes=15,
                register=eeg_register,
                obis=None,
                name=eeg_name,
                label=eeg_label,
                history_start=history_start,
            )
            if eeg_reading:
                readings.append(eeg_reading)
        return readings

    def historical_data(
        self,
        zaehlpunktnummer: str,
        date_from: date = None,
        date_until: date = None,
    ) -> list[dict[str, Any]]:
        """Return readings of a metering point.

        A call without dates is a poll: it reads a short window and includes the
        cumulative meter readings. A call with dates is a statistics history
        read and skips cumulative readings.
        """
        self._ensure_token()
        zaehlpunkt = str(zaehlpunktnummer or "").strip()
        if not zaehlpunkt:
            raise SmartmeterQueryError("No metering point given.")
        customer_id, info, _active = self._lookup_point(zaehlpunkt)
        if not customer_id:
            raise SmartmeterQueryError("Customer ID not found for metering point.")
        info = info or {}
        meter_name = str(
            info.get("zaehlpunktName") or info.get("customLabel") or "Smart Meter"
        ).strip()

        today = _today()
        history = date_from is not None or date_until is not None
        earliest = _years_before(today, HISTORY_MAX_YEARS)
        if history:
            first = parse_day(date_from)
            last = parse_day(date_until) or today
            if first is None:
                first = last - timedelta(days=self.reread_days)
            if first > last:
                first, last = last, first
            first = max(first, earliest)
            last = min(last, today)
            if first > last:
                return []
        else:
            first = today - timedelta(days=self.reread_days)
            last = today

        history_start = history_start_for(
            today, self.history, self.reread_days, earliest
        )
        readings: list[dict[str, Any]] = []
        if not history:
            readings.extend(
                self._cumulative_readings(customer_id, zaehlpunkt, first, last)
            )

        meta = self._profiles_for(customer_id, zaehlpunkt)
        direction = _direction_from_meta(meta, info)
        roles = meta.get("roles") or set()
        if direction == "production":
            quarter_role = const.ROLE_FEEDING_QUARTER
            daily_role = const.ROLE_FEEDING_DAILY
            register = "production"
            obis = "1-1:2.9.0"
            interval_name = "Energy Production Interval"
            interval_label = "Production"
            daily_name = "Energy Production Daily"
        else:
            quarter_role = const.ROLE_CONSUMPTION_QUARTER
            daily_role = const.ROLE_CONSUMPTION_DAILY
            register = "consumption"
            obis = "1-1:1.9.0"
            interval_name = "Energy Consumption Interval"
            interval_label = "Consumption"
            daily_name = "Energy Consumption Daily"

        if roles:
            quarter_roles = [quarter_role] if quarter_role in roles else []
            daily_roles = [daily_role] if daily_role in roles else []
            if not quarter_roles and not daily_roles:
                quarter_roles = [quarter_role]
                daily_roles = [daily_role]
        else:
            quarter_roles = [quarter_role]
            daily_roles = [daily_role]

        quarter_points: list[tuple[datetime, float, str]] = []
        for role in quarter_roles:
            try:
                quarter_points = self._bewegungsdaten(
                    customer_id,
                    zaehlpunkt,
                    role,
                    first,
                    last,
                    cache=not history,
                )
            except (SmartmeterLoginError, SmartmeterRateLimitError):
                raise
            except SmartmeterQueryError as err:
                LOGGER.debug(
                    "Wiener Netze: bewegungsdaten role %s of %s refused: %s",
                    role,
                    _mask(zaehlpunkt),
                    err,
                )
                quarter_points = []
            if quarter_points:
                break
        if quarter_points:
            interval = interval_reading(
                zaehlpunkt=zaehlpunkt,
                meter_name=meter_name,
                points=quarter_points,
                interval_minutes=15,
                register=register,
                obis=obis,
                name=interval_name,
                label=interval_label,
                history_start=history_start,
            )
            if interval:
                readings.append(interval)
            if meta.get("eeg_active"):
                readings.extend(
                    self._eeg_readings(
                        customer_id,
                        zaehlpunkt,
                        direction,
                        quarter_points,
                        first,
                        last,
                        history_start,
                        meter_name,
                        cache=not history,
                    )
                )
        else:
            daily_points: list[tuple[datetime, float, str]] = []
            for role in daily_roles:
                try:
                    daily_points = self._bewegungsdaten(
                        customer_id,
                        zaehlpunkt,
                        role,
                        first,
                        last,
                        cache=not history,
                    )
                except (SmartmeterLoginError, SmartmeterRateLimitError):
                    raise
                except SmartmeterQueryError as err:
                    LOGGER.debug(
                        "Wiener Netze: bewegungsdaten role %s of %s refused: %s",
                        role,
                        _mask(zaehlpunkt),
                        err,
                    )
                    daily_points = []
                if daily_points:
                    break
            if daily_points:
                daily = daily_reading(
                    zaehlpunkt=zaehlpunkt,
                    meter_name=meter_name,
                    points=daily_points,
                    obis=obis,
                    name=daily_name,
                    history_start=history_start,
                )
                if daily:
                    readings.append(daily)
            elif not history:
                self._warn_once(
                    ("empty", today, zaehlpunkt),
                    "Wiener Netze: no quarter-hour or daily values for metering point %s were returned",
                    _mask(zaehlpunkt),
                )

        if not history and readings:
            _apply_settles_at(readings, today)
        return _without_shadowed_cumulative(readings)

    def consumptions(self) -> list[dict[str, Any]]:
        """Return the portal's ready-made consumption statistics, cached for a day."""
        self._ensure_token()
        today = _today()
        if self._consumptions_cache is not None and self._consumptions_cache[0] == today:
            return [dict(item) for item in self._consumptions_cache[1]]
        payload = self._call_api("zaehlpunkt/consumptions", label="consumption statistics")
        items: list[dict[str, Any]] = []
        if isinstance(payload, Mapping):
            if any(
                key in payload
                for key in ("consumptionYesterday", "consumptionDayBeforeYesterday")
            ):
                items = [dict(payload)]
            elif isinstance(payload.get("zaehlpunkte"), list):
                items = [dict(item) for item in payload["zaehlpunkte"] if isinstance(item, Mapping)]
            elif isinstance(payload.get("consumptions"), list):
                items = [dict(item) for item in payload["consumptions"] if isinstance(item, Mapping)]
            elif isinstance(payload.get("values"), list):
                items = [dict(item) for item in payload["values"] if isinstance(item, Mapping)]
        elif isinstance(payload, list):
            items = [dict(item) for item in payload if isinstance(item, Mapping)]
        if len(items) == 1 and not (
            items[0].get("zaehlpunktnummer") or items[0].get("zaehlpunkt")
        ):
            points = self.metering_points_to_read()
            if len(points) == 1:
                items[0]["zaehlpunktnummer"] = points[0]
        self._consumptions_cache = (today, items)
        return [dict(item) for item in items]


class WienerNetzeOfficialClient(_PortalSessionMixin, SmartmeterClient):
    """Optional client for the official Wiener Netze developer API.

    The developer API uses OAuth2 client credentials and an API key. The
    reference implementation marks the API as not live-tested everywhere, so it
    is offered as a preview auth mode while portal login stays the default.
    """

    history_months_per_read = 1
    history_reads_per_import = 4

    def __init__(
        self,
        client_id,
        client_secret,
        api_key=None,
        *,
        reread_days=None,
        history=None,
        metering_points=None,
    ):
        super().__init__((client_id or "").strip(), client_secret or "")
        self.client_id = (client_id or "").strip()
        self.client_secret = client_secret or ""
        self.api_key = (api_key or "").strip()
        self.reread_days = limit_reread_days(reread_days, DEFAULT_REREAD_DAYS)
        self.history = history if history in HISTORY_CHOICES else DEFAULT_HISTORY
        self.metering_points = normalise_metering_points(metering_points)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._token: str | None = None
        self._token_exp: float = 0.0
        self._config: dict[str, Any] = {}
        self._config_monotonic: float | None = None
        self._config_retry_after: float = 0.0
        self._auth_base: str = const.AUTH_URL
        self._points: dict[str, dict[str, Any]] | None = None
        self._points_day: date | None = None
        self._warned: set[tuple[Any, ...]] = set()
        LOGGER.debug(
            "WienerNetzeOfficialClient initialised for client %s", _mask(self.client_id)
        )

    def _warn_once(self, key: tuple[Any, ...], message: str, *args: Any) -> None:
        if key in self._warned:
            LOGGER.debug(message, *args)
        else:
            self._warned.add(key)
            LOGGER.warning(message, *args)

    def is_login_expired(self) -> bool:
        return not self._token or time.monotonic() >= self._token_exp - TOKEN_SAFETY_SECONDS

    def is_logged_in(self) -> bool:
        return bool(self._token) and not self.is_login_expired()

    def _load_config(self, *, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if (
            not force
            and self._config
            and self._config_monotonic is not None
            and now - self._config_monotonic < CONFIG_TTL_SECONDS
        ):
            return self._config
        if not force and now < self._config_retry_after:
            return self._config
        config = _app_config(self.session)
        if config:
            self._config = config
            self._config_monotonic = now
            self._auth_base, _client_id = _keycloak_base(config)
        else:
            self._config_retry_after = now + CONFIG_RETRY_SECONDS
        return self._config

    def login(self):
        """Obtain an access token with OAuth2 client credentials."""
        if self.is_logged_in():
            return self
        if not self.client_id or not self.client_secret or not self.api_key:
            raise SmartmeterLoginError(
                "Wiener Netze official API needs client ID, client secret and API key."
            )
        self._load_config()
        url = _join_url(self._auth_base, "token")
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }
        try:
            response = self.session.post(url, data=data, timeout=REQUEST_TIMEOUT)
        except requests.exceptions.Timeout as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze token service timed out after {REQUEST_TIMEOUT} seconds."
            ) from err
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze token service could not be reached ({type(err).__name__})."
            ) from err
        if response.status_code != 200:
            if response.status_code == 429:
                self._map_status(response, "token service", login=True)
            if response.status_code in (400, 401, 403):
                raise SmartmeterLoginError(
                    f"Wiener Netze token request was rejected (HTTP {response.status_code})."
                )
            self._map_status(response, "token service", login=True)
        try:
            tokens = response.json()
        except (ValueError, TypeError) as err:
            raise SmartmeterLoginError("Wiener Netze token service returned no JSON.") from err
        if not isinstance(tokens, Mapping) or not tokens.get("access_token"):
            raise SmartmeterLoginError("Wiener Netze token service returned no access token.")
        self._token = str(tokens["access_token"])
        expires_in = _number(tokens.get("expires_in"))
        self._token_exp = time.monotonic() + (expires_in if expires_in and expires_in > 0 else 300)
        LOGGER.debug(
            "Wiener Netze official API token obtained (expires in %.0f s)", expires_in or 300
        )
        return self

    def _ensure_token(self) -> None:
        if self.is_login_expired():
            self.login()

    def _api_request(
        self, path: str, params: Mapping[str, Any] | None = None, *, retry: bool = True
    ) -> Any:
        self._ensure_token()
        url = _join_url(const.OFFICIAL_API_URL, path)
        headers = {
            "Authorization": f"Bearer {self._token}",
            "x-Gateway-APIKey": self.api_key,
            "Accept": "application/json",
        }
        try:
            response = self.session.get(
                url, params=params, headers=headers, timeout=REQUEST_TIMEOUT
            )
        except requests.exceptions.Timeout as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze official API timed out after {REQUEST_TIMEOUT} seconds."
            ) from err
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Wiener Netze official API could not be reached ({type(err).__name__})."
            ) from err
        if response.status_code in (401, 403) and retry:
            self._token = None
            self._token_exp = 0.0
            self.login()
            return self._api_request(path, params, retry=False)
        if response.status_code != 200:
            self._map_status(response, "official API")
        try:
            return response.json()
        except (ValueError, TypeError) as err:
            raise SmartmeterConnectionError(
                "Wiener Netze official API returned no JSON "
                f"(HTTP {response.status_code})."
            ) from err

    def _load_points(self, *, force: bool = False) -> dict[str, dict[str, Any]]:
        if (
            not force
            and self._points is not None
            and self._points_day == _today()
        ):
            return self._points
        payload = self._api_request("zaehlpunkte")
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, Mapping):
            items = payload.get("$rootArray")
            if not isinstance(items, list):
                items = payload.get("zaehlpunkte")
            if not isinstance(items, list):
                items = [payload]
        else:
            raise SmartmeterQueryError(
                "Wiener Netze official API zaehlpunkte returned an unexpected response."
            )
        points: dict[str, dict[str, Any]] = {}
        for item in items:
            if isinstance(item, str):
                number = item.strip()
                info: dict[str, Any] = {"zaehlpunktnummer": number}
            elif isinstance(item, Mapping):
                number = str(
                    item.get("zaehlpunktnummer") or item.get("zaehlpunkt") or ""
                ).strip()
                if not number:
                    continue
                info = dict(item)
                info["zaehlpunktnummer"] = number
                name = (
                    item.get("zaehlpunktname")
                    or item.get("zaehlpunktName")
                    or item.get("customLabel")
                )
                if isinstance(name, str) and name.strip():
                    info["zaehlpunktName"] = name.strip()
                if not info.get("device_model"):
                    info["device_model"] = "Wiener Netze smart meter (official API)"
            else:
                continue
            if number:
                points[number] = info
        self._points = points
        self._points_day = _today()
        return points

    def metering_points_to_read(self) -> list[str]:
        if self.metering_points:
            return list(self.metering_points)
        return list((self._points or {}).keys())

    def describe_metering_points(self) -> dict[str, dict[str, Any]]:
        if self._points is None:
            return {}
        return {number: dict(info) for number, info in self._points.items()}

    def zaehlpunkte(self) -> list[dict[str, Any]]:
        points = self._load_points()
        chosen = [
            dict(info)
            for number, info in points.items()
            if metering_point_selected(number, self.metering_points)
        ]
        return [{"zaehlpunkte": chosen}] if chosen else []

    def _official_messwerte(
        self,
        zaehlpunkt: str,
        wertetyp: str,
        first: date,
        last: date,
    ) -> Any:
        params = {
            "datumVon": first.isoformat(),
            "datumBis": last.isoformat(),
            "wertetyp": wertetyp,
        }
        payload = self._api_request(
            f"zaehlpunkte/{parse.quote(zaehlpunkt)}/messwerte", params
        )
        if not isinstance(payload, Mapping):
            raise SmartmeterQueryError(
                "Wiener Netze official API messwerte returned an unexpected response."
            )
        returned = payload.get("zaehlpunkt")
        if isinstance(returned, Mapping):
            returned = returned.get("zaehlpunktnummer")
        if returned is not None and str(returned).strip():
            if str(returned).strip().upper() != zaehlpunkt.strip().upper():
                raise SmartmeterQueryError(
                    "Wiener Netze official API answered for another metering point."
                )
        return payload

    def _official_cumulative(
        self, zaehlpunkt: str, first: date, last: date
    ) -> list[dict[str, Any]]:
        payload = self._official_messwerte(zaehlpunkt, "METER_READ", first, last)
        zaehlwerke = payload.get("zaehlwerke")
        if not isinstance(zaehlwerke, list):
            return []
        readings: list[dict[str, Any]] = []
        for work in zaehlwerke:
            if not isinstance(work, Mapping):
                continue
            obis = str(work.get("obisCode") or work.get("obis") or "").strip()
            if obis not in const.VALID_OBIS_CODES:
                continue
            unit = _first_value(work, _UNIT_KEYS)
            messwerte: list[dict[str, Any]] = []
            newest: datetime | None = None
            for item in work.get("messwerte") or []:
                if not isinstance(item, Mapping):
                    continue
                wh, reason = _energy_to_wh(
                    _first_value(item, _VALUE_KEYS), unit, default_unit="Wh"
                )
                if wh is None:
                    if reason and "unit" in reason:
                        self._warn_once(
                            ("official-unit", reason),
                            "Wiener Netze official API meter reading skipped (%s)",
                            reason,
                        )
                    continue
                zvon = _first_value(item, ("zeitVon", "zeitpunktVon", "start"))
                zbis = _first_value(item, ("zeitBis", "zeitpunktBis", "end"))
                messwerte.append(
                    {
                        "zeitVon": zvon,
                        "zeitBis": zbis,
                        "messwert": round(wh, 3),
                        "qualitaet": item.get("qualitaet"),
                    }
                )
                moment = parse_timestamp(zbis or zvon)
                if moment is not None and (newest is None or moment > newest):
                    newest = moment
            if not messwerte:
                continue
            reading: dict[str, Any] = {
                "obisCode": obis,
                "einheit": "Wh",
                "messwerte": messwerte,
            }
            if newest is not None:
                reading["data_until"] = newest.isoformat()
            readings.append(reading)
        return readings

    def _official_direction_points(
        self, zaehlpunkt: str, wertetyp: str, first: date, last: date
    ) -> dict[str, list[tuple[datetime, float, str]]]:
        daily = wertetyp == "DAY"
        chunk_days = DAILY_CHUNK_DAYS if daily else QUARTER_CHUNK_DAYS
        grouped: dict[str, list[tuple[datetime, float, str]]] = {}
        for chunk_first, chunk_last in _date_chunks(first, last, chunk_days):
            payload = self._official_messwerte(
                zaehlpunkt, wertetyp, chunk_first, chunk_last
            )
            directions = _series_directions(
                payload, daily=daily, default_unit="Wh"
            )
            for direction, points in directions.items():
                grouped.setdefault(direction, []).extend(points)
        for direction, points in list(grouped.items()):
            merged: dict[datetime, tuple[datetime, float, str]] = {}
            for start, wh, status in points:
                merged[start.astimezone(UTC)] = (start.astimezone(UTC), wh, status)
            grouped[direction] = [merged[key] for key in sorted(merged)]
        return grouped

    def historical_data(
        self,
        zaehlpunktnummer: str,
        date_from: date = None,
        date_until: date = None,
    ) -> list[dict[str, Any]]:
        zaehlpunkt = str(zaehlpunktnummer or "").strip()
        if not zaehlpunkt:
            raise SmartmeterQueryError("No metering point given.")
        if self._points is not None:
            known = {number.upper() for number in self._points}
            if known and zaehlpunkt.upper() not in known:
                raise SmartmeterQueryError(
                    f"Metering point {_mask(zaehlpunkt)} is not in the official API account."
                )
        today = _today()
        history = date_from is not None or date_until is not None
        earliest = _years_before(today, HISTORY_MAX_YEARS)
        if history:
            first = parse_day(date_from)
            last = parse_day(date_until) or today
            if first is None:
                first = last - timedelta(days=self.reread_days)
            if first > last:
                first, last = last, first
            first = max(first, earliest)
            last = min(last, today)
            if first > last:
                return []
        else:
            first = today - timedelta(days=self.reread_days)
            last = today
        history_start = history_start_for(
            today, self.history, self.reread_days, earliest
        )
        readings: list[dict[str, Any]] = []
        if not history:
            readings.extend(self._official_cumulative(zaehlpunkt, first, last))
        name = (self._points or {}).get(zaehlpunkt, {}).get("zaehlpunktName") or "Smart Meter"

        quarter = self._official_direction_points(
            zaehlpunkt, "QUARTER_HOUR", first, last
        )
        if quarter:
            for direction in ("consumption", "production"):
                points = quarter.get(direction)
                if not points:
                    continue
                production = direction == "production"
                reading = interval_reading(
                    zaehlpunkt=zaehlpunkt,
                    meter_name=str(name),
                    points=points,
                    interval_minutes=15,
                    register="production" if production else "consumption",
                    obis="1-1:2.9.0" if production else "1-1:1.9.0",
                    name=(
                        "Energy Production Interval"
                        if production
                        else "Energy Consumption Interval"
                    ),
                    label="Production" if production else "Consumption",
                    history_start=history_start,
                )
                if reading:
                    readings.append(reading)
            if not any("statistic_id" in reading for reading in readings):
                self._warn_once(
                    ("official-empty-quarter", today, zaehlpunkt),
                    "Wiener Netze official API returned no usable quarter-hour values for %s",
                    _mask(zaehlpunkt),
                )
        else:
            daily = self._official_direction_points(zaehlpunkt, "DAY", first, last)
            for direction in ("consumption", "production"):
                points = daily.get(direction)
                if not points:
                    continue
                production = direction == "production"
                reading = daily_reading(
                    zaehlpunkt=zaehlpunkt,
                    meter_name=str(name),
                    points=points,
                    obis="1-1:2.9.0" if production else "1-1:1.9.0",
                    name=(
                        "Energy Production Daily"
                        if production
                        else "Energy Consumption Daily"
                    ),
                    history_start=history_start,
                )
                if reading:
                    readings.append(reading)
        if not history and readings:
            _apply_settles_at(readings, today)
        return _without_shadowed_cumulative(readings)

    def consumptions(self) -> list[dict[str, Any]]:
        """The official developer API exposes no ready-made consumption statistics."""
        return []
