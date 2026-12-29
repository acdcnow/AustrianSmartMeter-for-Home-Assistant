"""Netz Oberösterreich eService portal client (unofficial API).

The portal is a single-page application backed by a JSON API. Sign-in uses
Keycloak's OpenID Connect authorization-code flow with PKCE; the access token
starts a portal session and its ``XSRF-TOKEN`` cookie authorizes POST requests.

The protocol follows the current community clients
``superbox-dev/netzooe_eservice_api``, ``VarChar42/hassio-netzooe-eservice`` and
``mrtnsch/netz-ooe-api-client``:

* ``GET service/v1.0/dashboard`` lists the active points of delivery.
* ``GET service/v1.0/dashboard/podDetail/{mpan}`` names their contracts and
  contract-account numbers.
* ``POST service/v1.0/consumptions/profile/active`` returns
  ``[{"profileValues": [{"datetime", "value", "status"}]}]``; the timestamps
  are UTC and values are in kWh.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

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

PORTAL_URL = "https://eservice.netzooe.at"
API_BASE = f"{PORTAL_URL}/service/v1.0"
DASHBOARD_URL = f"{API_BASE}/dashboard"
POD_DETAIL_URL = f"{API_BASE}/dashboard/podDetail"
PROFILE_URL = f"{API_BASE}/consumptions/profile/active"
PROFILES_URL = f"{API_BASE}/consumptions/profiles"
SESSION_URL = f"{API_BASE}/session"

KEYCLOAK_OIDC_URL = "https://login.netzooe.at/realms/ng/protocol/openid-connect"
KEYCLOAK_AUTH_URL = f"{KEYCLOAK_OIDC_URL}/auth"
KEYCLOAK_TOKEN_URL = f"{KEYCLOAK_OIDC_URL}/token"
KEYCLOAK_PREFIX = "https://login.netzooe.at/"
CLIENT_ID = "e-portal"
REDIRECT_URI = f"{PORTAL_URL}/app/portal/dashboard"

REQUEST_TIMEOUT = 30
DEFAULT_REREAD_DAYS = 7
HISTORY_YEARS = 1
USER_AGENT = "AustriaSmartmeter-HASS/1.5 (+https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant)"
COMMON_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json, text/plain, */*",
    "client-id": "netzonline",
}

GRID_OPERATOR = "Netz Oberösterreich GmbH"
DEVICE_MODEL = "Netz Oberösterreich smart meter"

_LOGIN_ACTION_RE = re.compile(r'"loginAction"\s*:\s*("(?:[^"\\]|\\.)*")')
_PROFILE_TYPES = {
    "STROM": ("ACTIVE_CURRENT", "consumption", "1-1:1.9.0", "Energy Consumption Interval", "Consumption"),
    "GAS": ("GAS_IN_KWH", "gas_consumption", "7-0:3.0.0", "Gas Consumption Interval", "Gas Consumption"),
}


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _jwt_expiry(token: str) -> float:
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        return float(data.get("exp") or 0.0)
    except (IndexError, TypeError, ValueError):
        return 0.0


def _login_action(page: str) -> str:
    match = _LOGIN_ACTION_RE.search(page)
    if match is None:
        raise SmartmeterQueryError(
            "Netz Oberösterreich login page contains no login form."
        )
    try:
        action = json.loads(match.group(1))
    except ValueError as err:
        raise SmartmeterQueryError(
            "Netz Oberösterreich login page has an unreadable login action."
        ) from err
    if not isinstance(action, str) or not action.startswith(KEYCLOAK_PREFIX):
        raise SmartmeterQueryError(
            "Netz Oberösterreich login form points to an unexpected host."
        )
    return action


def _authorization_code(location: str) -> str | None:
    parts = urlsplit(location)
    for query in (parts.fragment, parts.query):
        codes = parse_qs(query).get("code")
        if codes and codes[0]:
            return codes[0]
    return None


def _address_text(address: Any) -> str:
    if not isinstance(address, dict):
        return str(address or "").strip()
    street = " ".join(
        str(address.get(key) or "").strip() for key in ("street", "housenumber")
    ).strip()
    city = " ".join(
        str(address.get(key) or "").strip() for key in ("postcode", "city")
    ).strip()
    return ", ".join(part for part in (street, city) if part)


def _iter_profile_values(body: Any) -> list[dict[str, Any]]:
    """Collect the profile value dictionaries from any known response shape."""
    entries: list[dict[str, Any]] = []

    def visit(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                visit(item)
            return
        if not isinstance(node, dict):
            return
        for key in ("profileValues", "values", "profileData", "profile"):
            value = node.get(key)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        entries.append(item)
                return
        timestamp_keys = ("datetime", "startTimestamp", "timestamp", "from", "time")
        value = node.get("value")
        if any(key in node for key in timestamp_keys) or (
            "value" in node and not isinstance(value, (dict, list))
        ):
            entries.append(node)
            return
        for value in node.values():
            if isinstance(value, (dict, list)):
                visit(value)

    visit(body)
    return entries


def _extract_values(body: Any) -> list[tuple[datetime, float, str]]:
    points: list[tuple[datetime, float, str]] = []
    for entry in _iter_profile_values(body):
        start = parse_timestamp(
            entry.get("datetime")
            or entry.get("startTimestamp")
            or entry.get("timestamp")
            or entry.get("from")
            or entry.get("time")
        )
        if start is None:
            continue
        wh = energy_to_wh(
            entry.get("value", entry.get("amount", entry.get("wh"))),
            entry.get("unit"),
        )
        if wh is None:
            continue
        status = normalize_status(entry.get("status"))
        if status not in ("VALID", "ESTIMATED"):
            continue
        points.append((start, wh, status))
    return points


def _infer_interval_minutes(points: list[tuple[datetime, float, str]]) -> int | None:
    """Infer 15-minute, hourly or daily granularity from the timestamps."""
    ordered = sorted({point[0] for point in points})
    if len(ordered) < 2:
        return 15
    gaps = [
        int((later - earlier).total_seconds() // 60)
        for earlier, later in zip(ordered, ordered[1:])
        if later > earlier
    ]
    if not gaps:
        return 15
    smallest = min(gaps)
    if smallest <= 15:
        return 15
    if smallest <= 60:
        return 60
    return None


class NetzOberoesterreichClient(SmartmeterClient):
    """Client for the Netz Oberösterreich eService portal."""

    history_months_per_read = 1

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
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.reread_days = limit_reread_days(reread_days, DEFAULT_REREAD_DAYS)
        self.history = history if history in HISTORY_CHOICES else DEFAULT_HISTORY
        self.metering_points = normalise_metering_points(metering_points)
        self._token: str | None = None
        self._token_exp = 0.0
        self._xsrf: str | None = None
        self._login_time: datetime | None = None
        self._points: dict[str, dict[str, Any]] = {}
        self._details: dict[str, dict[str, Any]] = {}
        self._discovered: list[dict[str, Any]] | None = None

    # -------------------------------------------------------------- session

    def is_logged_in(self) -> bool:
        return bool(self._token and self._xsrf)

    def is_login_expired(self) -> bool:
        if not self.is_logged_in():
            return True
        return time.time() >= self._token_exp - 30

    def _ensure_session(self) -> None:
        if not self.is_logged_in() or self.is_login_expired():
            self.login()

    def _raw(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        allow_redirects: bool = False,
        **kwargs: Any,
    ) -> requests.Response:
        try:
            return self.session.request(
                method,
                url,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
                allow_redirects=allow_redirects,
                **kwargs,
            )
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Netz Oberösterreich portal could not be reached: {err}"
            ) from err

    def login(self):
        if not self.username or not self.password:
            raise SmartmeterLoginError(
                "Netz Oberösterreich needs the username and the password of the eService portal."
            )
        self.session.cookies.clear()
        self._token = None
        self._xsrf = None
        self._token_exp = 0.0
        self._login_time = None
        self._discovered = None
        self._points.clear()
        self._details.clear()

        verifier = secrets.token_urlsafe(64)
        challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
            .decode()
            .rstrip("=")
        )
        auth_params = {
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "response_mode": "fragment",
            "response_type": "code",
            "scope": "openid",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        response = self._raw(
            "GET",
            KEYCLOAK_AUTH_URL,
            params=auth_params,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
            allow_redirects=True,
        )
        if response.status_code != 200:
            raise SmartmeterConnectionError(
                f"Netz Oberösterreich login page answered HTTP {response.status_code}."
            )
        action = _login_action(response.text or "")

        response = self._raw(
            "POST",
            action,
            data={
                "username": self.username,
                "password": self.password,
                "credentialId": "",
            },
            headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
        )
        if response.status_code == 200:
            raise SmartmeterLoginError(
                "Netz Oberösterreich rejected the username or password."
            )
        if response.status_code not in (301, 302, 303, 307, 308):
            if response.status_code >= 500:
                raise SmartmeterConnectionError(
                    f"Netz Oberösterreich login answered HTTP {response.status_code}."
                )
            raise SmartmeterLoginError(
                f"Netz Oberösterreich login failed (HTTP {response.status_code})."
            )
        code = _authorization_code(response.headers.get("Location", ""))
        if not code:
            raise SmartmeterLoginError(
                "Netz Oberösterreich login did not return an authorization code."
            )

        response = self._raw(
            "POST",
            KEYCLOAK_TOKEN_URL,
            data={
                "client_id": CLIENT_ID,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
            },
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        )
        if response.status_code in (400, 401):
            raise SmartmeterLoginError(
                "Netz Oberösterreich token request was rejected."
            )
        if response.status_code != 200:
            raise SmartmeterConnectionError(
                f"Netz Oberösterreich token request answered HTTP {response.status_code}."
            )
        try:
            tokens = response.json()
        except ValueError as err:
            raise SmartmeterQueryError(
                "Netz Oberösterreich token response is not JSON."
            ) from err
        token = tokens.get("access_token") if isinstance(tokens, dict) else None
        if not isinstance(token, str) or not token:
            raise SmartmeterQueryError(
                "Netz Oberösterreich token response contains no access token."
            )
        expires_in = tokens.get("expires_in")
        try:
            fallback_exp = time.time() + float(expires_in)
        except (TypeError, ValueError):
            fallback_exp = time.time() + 300
        self._token = token
        self._token_exp = _jwt_expiry(token) or fallback_exp
        self._login_time = datetime.now(timezone.utc)

        response = self._raw(
            "GET",
            SESSION_URL,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json, text/plain, */*",
                "client-id": "netzonline",
                "Authorization": f"Bearer {token}",
            },
        )
        if response.status_code in (401, 403):
            raise SmartmeterLoginError(
                "Netz Oberösterreich rejected the Keycloak session."
            )
        if response.status_code != 200:
            raise SmartmeterConnectionError(
                f"Netz Oberösterreich session request answered HTTP {response.status_code}."
            )
        xsrf = (
            response.cookies.get("XSRF-TOKEN")
            or self.session.cookies.get("XSRF-TOKEN")
            or self.session.cookies.get("xsrf-token")
        )
        if not xsrf:
            try:
                body = response.json()
            except ValueError:
                body = {}
            if isinstance(body, dict):
                xsrf = (
                    body.get("xsrfToken")
                    or body.get("XSRF-TOKEN")
                    or body.get("token")
                )
        if not xsrf:
            raise SmartmeterQueryError(
                "Netz Oberösterreich session response contains no XSRF token."
            )
        self._xsrf = str(xsrf)
        self._login_time = datetime.now(timezone.utc)
        return self

    def _request(
        self, method: str, url: str, *, json_body: Any = None, retry: bool = True
    ) -> Any:
        self._ensure_session()
        headers = {
            **COMMON_HEADERS,
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._token}",
            "X-XSRF-TOKEN": self._xsrf or "",
        }
        response = self._raw(method, url, headers=headers, json=json_body)
        status = response.status_code
        if status == 401 and retry:
            self.login()
            return self._request(method, url, json_body=json_body, retry=False)
        if status == 401:
            raise SmartmeterLoginError(
                "Netz Oberösterreich denied the request (HTTP 401)."
            )
        if status >= 500:
            raise SmartmeterConnectionError(
                f"Netz Oberösterreich portal answered HTTP {status}."
            )
        if status != 200:
            raise SmartmeterQueryError(
                f"Netz Oberösterreich portal answered HTTP {status} for {url}."
            )
        try:
            return response.json()
        except ValueError as err:
            raise SmartmeterQueryError(
                "Netz Oberösterreich portal returned no JSON (maintenance page?)."
            ) from err

    # ---------------------------------------------------------- metering points

    def _pod_detail(self, pod: str) -> dict[str, Any]:
        data = self._request(
            "GET",
            f"{POD_DETAIL_URL}/{quote(pod, safe='')}"
            "?initialOnly=false&includeMessages=false&includeFeatures=false",
        )
        if not isinstance(data, dict):
            raise SmartmeterQueryError(
                "Netz Oberösterreich pod detail returned an unexpected response."
            )
        return data

    def _discover(self) -> list[dict[str, Any]]:
        self._ensure_session()
        if self._discovered is not None:
            return self._discovered
        dashboard = self._request("GET", DASHBOARD_URL)
        if not isinstance(dashboard, dict):
            raise SmartmeterQueryError(
                "Netz Oberösterreich dashboard returned an unexpected response."
            )
        pods: list[str] = []
        for entry in dashboard.get("podList") or []:
            if isinstance(entry, str):
                pod = entry
            elif isinstance(entry, dict):
                if entry.get("podActive") is False:
                    continue
                pod = entry.get("pod") or entry.get("meterPointAdministrationNumber")
            else:
                continue
            if pod and str(pod) not in pods:
                pods.append(str(pod))

        if not pods:
            try:
                profiles = self._request(
                    "GET", f"{PROFILES_URL}?branch=STROM&activeOnly=true"
                )
            except SmartmeterQueryError as err:
                LOGGER.debug("Netz Oberösterreich profile listing failed: %s", err)
                profiles = []
            for entry in profiles if isinstance(profiles, list) else []:
                if not isinstance(entry, dict):
                    continue
                pod = (
                    entry.get("meterPointAdministrationNumber")
                    or entry.get("meterPoint")
                    or entry.get("pod")
                )
                if pod and str(pod) not in pods:
                    pods.append(str(pod))

        points: list[dict[str, Any]] = []
        details: dict[str, dict[str, Any]] = {}
        first_error: SmartmeterQueryError | None = None
        for pod in pods:
            try:
                detail = self._pod_detail(pod)
            except SmartmeterQueryError as err:
                LOGGER.debug("Netz Oberösterreich pod %s detail failed: %s", pod, err)
                if first_error is None:
                    first_error = err
                continue
            mpan = str(detail.get("meterPointAdministrationNumber") or pod)
            branch = str(detail.get("branch") or "STROM").strip().upper() or "STROM"
            profile_type, register, obis, reading_name, label = _PROFILE_TYPES.get(
                branch, _PROFILE_TYPES["STROM"]
            )
            contracts = detail.get("contracts") or []
            contract = next(
                (
                    item
                    for item in contracts
                    if isinstance(item, dict) and item.get("active")
                ),
                next((item for item in contracts if isinstance(item, dict)), {}),
            )
            account_obj = contract.get("contractAccount") if isinstance(contract, dict) else {}
            account = (
                account_obj.get("contractAccountNumber")
                if isinstance(account_obj, dict)
                else None
            ) or (contract.get("contractAccountNumber") if isinstance(contract, dict) else None) or detail.get("contractAccountNumber")
            if not account:
                LOGGER.debug("Netz Oberösterreich pod %s has no contract account", mpan)
                if first_error is None:
                    first_error = SmartmeterQueryError(
                        f"Netz Oberösterreich pod {mpan} has no contract account number."
                    )
                continue
            address = _address_text(detail.get("address"))
            meter_number = str(detail.get("actualMeter") or "").strip()
            name = (
                str(detail.get("description") or "").strip()
                or address
                or f"Netz Oberösterreich {mpan}"
            )
            info = {
                "zaehlpunktnummer": mpan,
                "zaehlpunktName": name,
                "zaehlpunktAnlagentyp": "Gas" if branch == "GAS" else "Strom",
                "meterPointAdministrationNumber": mpan,
                "contractAccountNumber": str(account),
                "contractNumber": str(contract.get("contractNumber") or ""),
                "branch": branch,
                "meterNumber": meter_number,
                "adresse": address,
                "geschaeftspartner": GRID_OPERATOR,
                "device_model": f"{DEVICE_MODEL} ({branch.lower()})" if branch else DEVICE_MODEL,
            }
            supplier = detail.get("supplier")
            if isinstance(supplier, dict) and supplier.get("name"):
                info["lieferant"] = str(supplier["name"])
            self._points[mpan] = {
                "info": info,
                "account": str(account),
                "profile_type": profile_type,
                "register": register,
                "obis": obis,
                "reading_name": reading_name,
                "label": label,
                "smart_meter_active": bool(detail.get("smartMeterActive")),
            }
            details[mpan] = detail
            points.append(info)
        if not points and first_error is not None:
            raise first_error
        self._discovered = points
        self._details = details
        return points

    def describe_metering_points(self) -> dict[str, dict[str, Any]]:
        """Return the cached metering points without making a request."""
        return {
            key: dict(value.get("info") or {})
            for key, value in self._points.items()
        }

    def zaehlpunkte(self) -> list[dict[str, Any]]:
        points = self._discover()
        selected = [
            dict(info)
            for info in points
            if metering_point_selected(
                str(info.get("zaehlpunktnummer") or ""), self.metering_points
            )
        ]
        return [{"zaehlpunkte": selected}] if selected else []

    # --------------------------------------------------------------- readings

    def _profile_values(
        self, point: dict[str, Any], first: date, last: date
    ) -> list[tuple[datetime, float, str]]:
        payload = {
            "dimension": "ENERGY",
            "pods": [
                {
                    "contractAccountNumber": point["account"],
                    "meterPointAdministrationNumber": point["info"][
                        "meterPointAdministrationNumber"
                    ],
                    "type": point["profile_type"],
                    "timerange": {
                        "from": first.isoformat(),
                        "to": last.isoformat(),
                    },
                    "bestAvailableGranularity": "QUARTER_OF_AN_HOUR",
                }
            ],
        }
        body = self._request("POST", PROFILE_URL, json_body=payload)
        return _extract_values(body)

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
        if key not in self._points:
            self._discover()
        point = self._points.get(key)
        if point is None:
            raise SmartmeterQueryError(
                f"{key} is not a metering point of this Netz Oberösterreich account."
            )
        if not point.get("smart_meter_active"):
            LOGGER.debug(
                "Netz Oberösterreich: smart meter of %s is not active; no values available",
                key,
            )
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
            today, self.history, self.reread_days, _years_before(today, HISTORY_YEARS)
        )
        if first < history_start:
            first = history_start
        if first > last:
            return []

        raw_points = self._profile_values(point, first, last)
        if not raw_points:
            return []
        info = point["info"]
        meter_name = str(info.get("zaehlpunktName") or key)
        if _infer_interval_minutes(raw_points) is None:
            by_day: dict[date, tuple[float, list[str]]] = {}
            for start, wh, status in raw_points:
                day = start.astimezone(VIENNA).date()
                if day < first or day > last:
                    continue
                entry = by_day.setdefault(day, (0.0, []))
                by_day[day] = (entry[0] + wh, [*entry[1], status])
            daily_points = [
                (
                    local_midnight(day),
                    by_day[day][0],
                    "VALID"
                    if all(item == "VALID" for item in by_day[day][1])
                    else "ESTIMATED",
                )
                for day in sorted(by_day)
            ]
            reading = daily_reading(
                zaehlpunkt=key,
                meter_name=meter_name,
                points=daily_points,
                obis=point["obis"],
                name=f"{point['label']} Daily",
                history_start=history_start,
            )
            return [reading] if reading else []

        step_minutes = _infer_interval_minutes(raw_points) or 15
        points = [
            (start, wh, status)
            for start, wh, status in raw_points
            if first <= start.astimezone(VIENNA).date() <= last
        ]
        reading = interval_reading(
            zaehlpunkt=key,
            meter_name=meter_name,
            points=points,
            interval_minutes=step_minutes,
            register=point["register"],
            obis=point["obis"],
            name=point["reading_name"],
            label=point["label"],
            history_start=history_start,
        )
        return [reading] if reading else []

    def consumptions(self) -> list[dict[str, Any]]:
        return []
