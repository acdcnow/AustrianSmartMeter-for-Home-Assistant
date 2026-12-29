"""Netz Burgenland (IDSpecto enVIEW) customer portal client.

The portal's web application talks to an internal API at
``https://smartmeter.netzburgenland.at/enVIEW/enVIEW.Portal.Api/``:

* ``POST api/account/login`` returns linked accounts and their bearer tokens.
* ``GET api/{type}/values/normal`` returns a series of values for a metering
  point and value identifier; ``timeParameter=original`` gives the 15-minute
  values and ``daily`` the daily values.
* Value identifiers starting with ``1-0:1.8.`` are consumption, those starting
  with ``1-0:2.8.`` are feed-in. The suffix ``*H15`` / interval 900 marks the
  15-minute series, ``*H24`` / 86400 the daily series.

The protocol follows the community clients, notably the fhempy
``netzburgenland_smartmeter`` module. The API is unofficial and may change.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from .base import SmartmeterClient
from .errors import (
    SmartmeterConnectionError,
    SmartmeterLoginError,
    SmartmeterQueryError,
)
from .reading_builders import (
    DEFAULT_HISTORY,
    HISTORY_CHOICES,
    VIENNA,
    daily_reading,
    energy_to_wh,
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

API_BASE = "https://smartmeter.netzburgenland.at/enVIEW/enVIEW.Portal.Api/"
PORTAL_URL = "https://smartmeter.netzburgenland.at/enview/enView.Portal/"
REQUEST_TIMEOUT = 30
SESSION_MAX_AGE = timedelta(minutes=50)
DEFAULT_REREAD_DAYS = 4
DEFAULT_TYPE = "MeterReadingSequence"
USER_AGENT = "AustriaSmartmeter-HASS/1.5 (+https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant)"

GRID_OPERATOR = "Netz Burgenland GmbH"
DEVICE_MODEL = "Netz Burgenland smart meter"


def normalise_enview_host(value: Any) -> str:
    """Return the https origin of an enVIEW customer portal address."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("No portal address given.")
    if not re.match(r"^[a-z][a-z0-9+.-]*://", text, re.IGNORECASE):
        text = f"https://{text}"
    parts = urlsplit(text)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("The portal address is not a valid URL.")
    if parts.username or parts.password:
        raise ValueError("The portal address must not contain credentials.")
    path = parts.path.lower()
    if path not in ("", "/") and "enview" not in path:
        raise ValueError("The address is not an enVIEW portal address.")
    hostname = parts.hostname.lower().rstrip(".")
    netloc = f"{hostname}:{parts.port}" if parts.port else hostname
    return f"https://{netloc}"


_FLOW_PREFIXES = {"consumption": "1-0:1.8.", "feedin": "1-0:2.8."}
_FLOW_READINGS = {
    "consumption": ("consumption", "1-1:1.9.0", "Energy Consumption Interval", "Consumption"),
    "feedin": ("production", "1-1:2.9.0", "Energy Production Interval", "Production"),
}


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _inner_message(body: Any) -> dict[str, Any]:
    """The portal wraps a JSON object as a string in ``message``."""
    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, str):
        return {}
    try:
        inner = json.loads(message)
    except ValueError:
        return {"message": message}
    return inner if isinstance(inner, dict) else {"message": message}


def _login_error(
    status: int,
    body: Any,
    *,
    provider: str = "Netz Burgenland",
    portal_url: str = PORTAL_URL,
) -> SmartmeterLoginError:
    if isinstance(body, dict) and body.get("mustChangePassword"):
        return SmartmeterLoginError(
            f"{provider} asks for a new password; change it in the customer portal "
            f"({portal_url})."
        )
    inner = _inner_message(body)
    wrong = (
        inner.get("errorCode") == "ErrCodeUserPasswordInvalid"
        or str(inner.get("status")) == "401"
    )
    if wrong or status in (401, 403):
        return SmartmeterLoginError(f"{provider} rejected the username or password.")
    if status >= 500:
        return SmartmeterLoginError(f"{provider} portal is not available (HTTP {status}).")
    detail = inner.get("message") or (body.get("message") if isinstance(body, dict) else "")
    return SmartmeterLoginError(
        f"{provider} login failed (HTTP {status}): {detail or 'no details'}"
    )


def _format_address(address: Any) -> str:
    if not isinstance(address, dict):
        return str(address or "").strip()
    street = " ".join(
        str(address.get(key) or "").strip() for key in ("street", "houseNumber")
    ).strip()
    city = " ".join(
        str(address.get(key) or "").strip() for key in ("postalCode", "city")
    ).strip()
    return ", ".join(part for part in (street, city) if part)


def _flow_of(identifier: str) -> str | None:
    for flow, prefix in _FLOW_PREFIXES.items():
        if identifier.startswith(prefix):
            return flow
    return None


def _add_value_id(flows: dict[str, dict[str, Any]], value: dict[str, Any]) -> None:
    identifier = str(value.get("identifier") or "").strip()
    flow = _flow_of(identifier)
    if flow is None:
        return
    interval = value.get("measuringIntervalSeconds")
    if identifier.endswith("*H15") or interval == 900:
        kind = "q15"
    elif identifier.endswith("*H24") or interval == 86400:
        kind = "daily"
    else:
        return
    entry = flows.setdefault(
        flow, {"q15": None, "daily": [], "type": None}
    )
    if kind == "daily":
        if identifier not in entry["daily"]:
            entry["daily"].append(identifier)
    elif entry["q15"] is None:
        entry["q15"] = identifier
    entry["type"] = entry["type"] or value.get("type") or DEFAULT_TYPE


def _series_values(body: Any) -> list[tuple[datetime, float, str]]:
    """Return ``(start, Wh, status)`` from a values response."""
    series: list[dict[str, Any]] = []
    if isinstance(body, dict):
        series = [body]
    elif isinstance(body, list):
        if body and isinstance(body[0], dict) and "startTimestamp" in body[0]:
            series = [{"data": body}]
        else:
            series = [item for item in body if isinstance(item, dict)]
    points: list[tuple[datetime, float, str]] = []
    for item in series:
        for entry in item.get("data") or []:
            if not isinstance(entry, dict):
                continue
            start = parse_timestamp(entry.get("startTimestamp"))
            if start is None:
                start = parse_timestamp(entry.get("endTimestamp"))
                if start is not None:
                    start -= timedelta(minutes=15)
            if start is None:
                continue
            wh = energy_to_wh(entry.get("value"), entry.get("unit"))
            if wh is None:
                continue
            # A value without a status is considered final; the portal usually
            # sends "VALID" or an empty string.
            status = normalize_status(entry.get("status"))
            points.append((start, wh, status))
    return points


class NetzBurgenlandClient(SmartmeterClient):
    """Client for the Netz Burgenland smart meter portal (enVIEW)."""

    history_months_per_read = 3

    def __init__(
        self,
        username,
        password,
        *,
        api_base: str | None = None,
        portal_url: str | None = None,
        provider_name: str | None = None,
        grid_operator: str | None = None,
        device_model: str | None = None,
        reread_days=None,
        history=None,
        metering_points=None,
    ):
        super().__init__((username or "").strip(), password or "")
        self.api_base = api_base or API_BASE
        self.portal_url = portal_url or PORTAL_URL
        self.provider_name = provider_name or "Netz Burgenland"
        self.grid_operator = grid_operator or GRID_OPERATOR
        self.device_model = device_model or DEVICE_MODEL
        self.reread_days = limit_reread_days(reread_days, DEFAULT_REREAD_DAYS)
        self.history = history if history in HISTORY_CHOICES else DEFAULT_HISTORY
        self.metering_points = normalise_metering_points(metering_points)
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
                "Referer": self.portal_url,
            }
        )
        self._accounts: list[dict[str, Any]] = []
        self._login_time: datetime | None = None
        self._points: list[dict[str, Any]] = []
        self._point_by_id: dict[str, dict[str, Any]] = {}
        self._flows: dict[str, dict[str, dict[str, Any]]] = {}
        self._point_accounts: dict[str, Any] = {}

    # -------------------------------------------------------------- session

    def is_logged_in(self) -> bool:
        return bool(self._accounts)

    def is_login_expired(self) -> bool:
        if self._login_time is None:
            return True
        return datetime.now(timezone.utc) - self._login_time >= SESSION_MAX_AGE

    def _ensure_session(self) -> None:
        if not self.is_logged_in() or self.is_login_expired():
            self.login()

    def _headers(self, token: str | None = None) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "Referer": self.portal_url,
        }
        if token:
            headers["Authorization"] = token
        return headers

    def _token(self, account_id: Any) -> str:
        account = next(
            (item for item in self._accounts if item.get("identifier") == account_id),
            self._accounts[0] if self._accounts else None,
        )
        token = str((account or {}).get("token") or "").strip()
        if token and not token.lower().startswith("bearer "):
            token = f"Bearer {token}"
        return token

    def _json(self, response: requests.Response, what: str) -> Any:
        text = response.text or ""
        if not text.strip():
            return None
        try:
            return response.json()
        except ValueError as err:
            raise SmartmeterQueryError(
                f"{self.provider_name} returned no JSON for {what}."
            ) from err

    def login(self):
        if not self.username or not self.password:
            raise SmartmeterLoginError(
                f"{self.provider_name} needs the username or e-mail address and the "
                "password of the customer portal."
            )
        try:
            response = self.session.post(
                self.api_base + "api/account/login",
                json={
                    "usernameOrEMail": self.username,
                    "password": self.password,
                    "rememberMe": False,
                },
                headers=self._headers(),
                timeout=REQUEST_TIMEOUT,
            )
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"{self.provider_name} portal could not be reached: {err}"
            ) from err

        status = response.status_code
        try:
            body = self._json(response, "login")
        except SmartmeterQueryError:
            body = None
        ok = (
            200 <= status < 300
            and isinstance(body, dict)
            and body.get("success") is not False
            and isinstance(body.get("data"), dict)
        )
        if not ok:
            self._accounts = []
            self._login_time = None
            raise _login_error(
                status, body, provider=self.provider_name, portal_url=self.portal_url
            )
        data = body["data"]
        if body.get("mustChangePassword") or data.get("mustChangePassword"):
            self._accounts = []
            self._login_time = None
            raise _login_error(
                status,
                {"mustChangePassword": True},
                provider=self.provider_name,
                portal_url=self.portal_url,
            )
        accounts = data.get("linkedAccounts") or []
        if not accounts:
            self._accounts = []
            self._login_time = None
            raise SmartmeterLoginError(
                f"No metering points are linked to this {self.provider_name} account."
            )
        self._accounts = [item for item in accounts if isinstance(item, dict)]
        self._login_time = datetime.now(timezone.utc)
        self._build_points()
        return self

    def _get(
        self,
        path: str,
        params: dict[str, Any],
        account_id: Any,
        *,
        retry: bool = True,
    ) -> Any:
        self._ensure_session()
        clean = {key: value for key, value in params.items() if value is not None}
        try:
            response = self.session.get(
                self.api_base + path,
                params=clean,
                headers=self._headers(self._token(account_id)),
                timeout=REQUEST_TIMEOUT,
            )
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Netz Burgenland portal could not be reached: {err}"
            ) from err

        status = response.status_code
        if status in (401, 403):
            self._accounts = []
            self._login_time = None
            if retry:
                self.login()
                return self._get(path, params, account_id, retry=False)
            raise SmartmeterLoginError(
                f"Netz Burgenland denied access (HTTP {status})."
            )
        if status >= 500:
            raise SmartmeterConnectionError(
                f"Netz Burgenland portal answered HTTP {status} for {path}."
            )
        if status >= 400:
            raise SmartmeterQueryError(
                f"Netz Burgenland portal answered HTTP {status} for {path}."
            )
        return self._json(response, path)

    # ---------------------------------------------------------- metering points

    @staticmethod
    def _category_label(category: str) -> str:
        upper = category.upper()
        if "GAS" in upper:
            return "Gas"
        if "STROM" in upper or "ELECT" in upper:
            return "Strom"
        return category

    def _build_points(self) -> None:
        points: dict[str, dict[str, Any]] = {}
        flows_by_point: dict[str, dict[str, dict[str, Any]]] = {}
        accounts_by_point: dict[str, Any] = {}
        for account in self._accounts:
            account_id = account.get("identifier")
            modes = (
                account.get("operModesAtMeterPts")
                or account.get("operatingModesAtMeterPoints")
                or []
            )
            for mode in modes:
                if not isinstance(mode, dict):
                    continue
                mp_id = (
                    mode.get("meteringPointIdentifier")
                    or mode.get("meteringPoint")
                    or mode.get("id")
                )
                if not mp_id:
                    continue
                key = str(mp_id)
                category = str(mode.get("category") or "").strip()
                address = _format_address(mode.get("address"))
                flows = flows_by_point.setdefault(key, {})
                values = (
                    mode.get("valueIdentifiers")
                    or mode.get("valueIds")
                    or mode.get("values")
                    or []
                )
                for value in values:
                    if isinstance(value, dict):
                        _add_value_id(flows, value)
                if key not in points:
                    points[key] = {
                        "zaehlpunktnummer": key,
                        "zaehlpunktName": address or f"{self.provider_name} {key}",
                        "zaehlpunktAnlagentyp": self._category_label(category),
                        "kategorie": category,
                        "adresse": address,
                        "geschaeftspartner": self.grid_operator,
                        "device_model": self.device_model,
                    }
                    accounts_by_point[key] = account_id
                elif address and not points[key].get("adresse"):
                    points[key]["adresse"] = address
                    points[key]["zaehlpunktName"] = address
        self._points = list(points.values())
        self._point_by_id = points
        self._flows = flows_by_point
        self._point_accounts = accounts_by_point

    def describe_metering_points(self) -> dict[str, dict[str, Any]]:
        """Return the cached metering points without making a request."""
        return dict(self._point_by_id)

    def zaehlpunkte(self) -> list[dict[str, Any]]:
        self._ensure_session()
        if not self._points:
            self._build_points()
        selected = [
            dict(info)
            for key, info in self._point_by_id.items()
            if metering_point_selected(key, self.metering_points)
        ]
        return [{"zaehlpunkte": selected}] if selected else []

    # --------------------------------------------------------------- readings

    def _values(
        self,
        point: dict[str, Any],
        value_id: str,
        value_type: str | None,
        start: datetime,
        end: datetime,
        time_parameter: str,
    ) -> list[tuple[datetime, float, str]]:
        key = point["zaehlpunktnummer"]
        account_id = self._point_accounts.get(key)
        body = self._get(
            f"api/{value_type or DEFAULT_TYPE}/values/normal",
            {
                "meteringPointIdentifier": key,
                "valueIdentifier": value_id,
                "from": _iso_utc(start),
                "to": _iso_utc(end),
                "name": "Verbrauch",
                "timeParameter": time_parameter,
            },
            account_id,
        )
        return _series_values(body)

    def historical_data(
        self,
        zaehlpunktnummer: str,
        date_from: date | None = None,
        date_until: date | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_session()
        key = str(zaehlpunktnummer or "").strip()
        if not key:
            raise SmartmeterQueryError("No metering point given.")
        point = self._point_by_id.get(key)
        if point is None:
            raise SmartmeterQueryError(
                f"{key} is not a metering point of this Netz Burgenland account."
            )
        flows = self._flows.get(key) or {}
        if not flows:
            return []

        today = datetime.now(VIENNA).date()
        first = parse_day(date_from) if date_from is not None else None
        last = parse_day(date_until) if date_until is not None else None
        if first is None and last is None:
            first, last = today - timedelta(days=self.reread_days), today
        elif first is None:
            first = last - timedelta(days=self.reread_days)
        elif last is None:
            last = today
        if first > last:
            first, last = last, first
        if last > today:
            last = today
        history_start = history_start_for(
            today, self.history, self.reread_days, _years_before(today, 3)
        )
        if first < history_start:
            first = history_start
        if first > last:
            return []

        start = local_midnight(first)
        end = local_midnight(last + timedelta(days=1))
        now = datetime.now(timezone.utc)
        if end > now:
            end = now
        if start >= end:
            return []

        readings: list[dict[str, Any]] = []
        name = str(point.get("zaehlpunktName") or key)
        for flow in ("consumption", "feedin"):
            spec = flows.get(flow)
            if not spec:
                continue
            register, obis, reading_name, label = _FLOW_READINGS[flow]
            value_type = spec.get("type")
            points: list[tuple[datetime, float, str]] = []
            if spec.get("q15"):
                points = [
                    item
                    for item in self._values(
                        point, spec["q15"], value_type, start, end, "original"
                    )
                    if start <= item[0] < end
                ]
            if points:
                reading = interval_reading(
                    zaehlpunkt=key,
                    meter_name=name,
                    points=points,
                    interval_minutes=15,
                    register=register,
                    obis=obis,
                    name=reading_name,
                    label=label,
                    history_start=history_start,
                )
                if reading:
                    readings.append(reading)
                continue

            daily_ids = spec.get("daily") or []
            if not daily_ids:
                continue
            per_day: dict[date, float] = {}
            statuses: dict[date, list[str]] = {}
            for value_id in daily_ids:
                for start_time, wh, status in self._values(
                    point, value_id, value_type, start, end, "daily"
                ):
                    day = start_time.astimezone(VIENNA).date()
                    if day < first or day > last:
                        continue
                    per_day[day] = per_day.get(day, 0.0) + wh
                    statuses.setdefault(day, []).append(status)
            daily_points = [
                (
                    local_midnight(day),
                    per_day[day],
                    "VALID"
                    if all(status == "VALID" for status in statuses[day])
                    else "ESTIMATED",
                )
                for day in sorted(per_day)
            ]
            reading = daily_reading(
                zaehlpunkt=key,
                meter_name=name,
                points=daily_points,
                obis=obis,
                name=f"{label} Daily",
                history_start=history_start,
            )
            if reading:
                readings.append(reading)
        return readings

    def consumptions(self) -> list[dict[str, Any]]:
        return []


class GenericEnviewClient(NetzBurgenlandClient):
    """Client for another grid operator using an IDSpecto enVIEW portal."""

    def __init__(
        self,
        username,
        password,
        portal_host: str,
        *,
        reread_days=None,
        history=None,
        metering_points=None,
    ):
        origin = normalise_enview_host(portal_host)
        hostname = urlsplit(origin).hostname or origin
        super().__init__(
            username,
            password,
            api_base=f"{origin}/enVIEW/enVIEW.Portal.Api/",
            portal_url=f"{origin}/enVIEW/enView.Portal/",
            provider_name=hostname,
            grid_operator=hostname,
            device_model=f"{hostname} smart meter",
            reread_days=reread_days,
            history=history,
            metering_points=metering_points,
        )
