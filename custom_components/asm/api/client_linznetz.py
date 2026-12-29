"""LINZ NETZ Serviceportal client (unofficial JSF/Keycloak portal).

LINZ NETZ offers no API. Its consumption page is a Jakarta Faces application
behind Keycloak SSO; the CSV export can be fetched for any date range at once.
The flow follows the community integration ``askoe-linz-stamm/smartstamm-linznetz``:
open the page, sign in when needed, switch to quarter-hour or daily values, show
the period and download the CSV export.
"""
from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
from datetime import date, datetime, timedelta, timezone
from html import unescape
from typing import Any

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
    history_start_for,
    interval_reading,
    limit_reread_days,
    local_midnight,
    parse_day,
)

LOGGER = logging.getLogger(__name__)

PORTAL_URL = "https://services.linznetz.at/verbrauchsdateninformation/consumption.jsf"
REQUEST_TIMEOUT = 60
SESSION_MAX_AGE = timedelta(minutes=20)
DEFAULT_REREAD_DAYS = 7
HISTORY_YEARS = 3
USER_AGENT = "AustriaSmartmeter-HASS/1.5 (+https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant)"

GRID_OPERATOR = "LINZ NETZ GmbH"
DEVICE_MODEL = "LINZ NETZ smart meter"

_FORM = "myForm1"
_SHOW_BUTTON = f"{_FORM}:btnIdA1"
_AJAX_HEADERS = {
    "Faces-Request": "partial/ajax",
    "X-Requested-With": "XMLHttpRequest",
}
_QUARTER = "ConsumQuarter"
_DAILY = "ConsumDaily"
_CSV_HEADER = ["Datum von", "Datum bis", "Energiemenge in kWh"]
_DAILY_CSV_HEADER = ["Datum", "Energiemenge in kWh"]

_LOGIN_FORM_RE = re.compile(
    r'<form[^>]*action="([^"]*/login-actions/authenticate[^"]*)"', re.IGNORECASE
)
_VIEW_STATE_RE = re.compile(
    r'name="jakarta\.faces\.ViewState"[^>]*value="([^"]+)"'
    r'|ViewState:0"><!\[CDATA\[([^\]]+)\]\]>'
)
_KIND_FIELD_RE = re.compile(r'name="(myForm1:[^"]*grid_eval:selectedClass)"')
_UNIT_FIELD_RE = re.compile(
    r'name="(myForm1:[^"]*:selectedClass)"[^>]*value="KWH"'
)
_EXPORT_RE = re.compile(r'id="(myForm1:exportAreaID:[^"]+)"')
_NO_DATA_RE = re.compile("Verbrauchswerte können leider nicht angezeigt werden")


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _fail(code: str, message: str) -> SmartmeterQueryError:
    return SmartmeterQueryError(f"LINZ NETZ portal changed ({code}): {message}")


def _find(pattern: re.Pattern[str], text: str, code: str, what: str) -> str:
    match = pattern.search(text)
    if match is None:
        raise _fail(code, f"{what} not found")
    return match.group(1)


def _view_state(text: str, fallback: str | None = None) -> str:
    match = _VIEW_STATE_RE.search(text)
    if match is not None:
        return match.group(1) or match.group(2)
    if fallback is None:
        raise _fail("view-state", "ViewState not found")
    return fallback


def parse_quarter_hours(text: str) -> dict[datetime, float]:
    """Map the UTC start of every quarter hour in the CSV export to its kWh."""
    readings: dict[datetime, float] = {}
    previous: datetime | None = None
    rows = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=";")
    if next(rows, [])[:3] != _CSV_HEADER:
        raise _fail("csv-format", "CSV export has other columns")
    for row in rows:
        if len(row) < 3 or not row[2]:
            continue
        try:
            local = datetime.strptime(row[0], "%d.%m.%Y %H:%M")
            value = float(row[2].replace(",", "."))
        except ValueError as err:
            raise _fail("csv-format", "CSV export has another format") from err
        start = local.replace(tzinfo=VIENNA).astimezone(timezone.utc)
        if previous is not None and start <= previous:
            start = local.replace(tzinfo=VIENNA, fold=1).astimezone(timezone.utc)
        readings[start] = value
        previous = start
    return readings


def is_daily_export(text: str) -> bool:
    """Whether ``text`` is the daily export offered before quarter hours are enabled."""
    first_line = text.lstrip("\ufeff").split("\n", 1)[0].strip().split(";")
    return first_line[:2] == _DAILY_CSV_HEADER


def parse_daily_values(text: str) -> list[tuple[datetime, float, int]]:
    """List the UTC start, kWh and length in hours (23 to 25) of every reported day."""
    days: list[tuple[datetime, float, int]] = []
    rows = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter=";")
    if next(rows, [])[:2] != _DAILY_CSV_HEADER:
        raise _fail("csv-format", "CSV export has other columns")
    for row in rows:
        if len(row) < 2 or not row[1]:
            continue
        try:
            day = datetime.strptime(row[0], "%d.%m.%Y").date()
            value = float(row[1].replace(",", "."))
        except ValueError as err:
            raise _fail("csv-format", "CSV export has another format") from err
        start = datetime.combine(day, datetime.min.time(), VIENNA).astimezone(timezone.utc)
        end = datetime.combine(day + timedelta(days=1), datetime.min.time(), VIENNA).astimezone(timezone.utc)
        days.append((start, value, round((end - start).total_seconds() / 3600)))
    return days


class LinzNetzClient(SmartmeterClient):
    """Client for the LINZ NETZ Serviceportal."""

    history_months_per_read = 36

    def __init__(self, username, password, *, reread_days=None, history=None):
        super().__init__((username or "").strip(), password or "")
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})
        self.reread_days = limit_reread_days(reread_days, DEFAULT_REREAD_DAYS)
        self.history = history if history in HISTORY_CHOICES else DEFAULT_HISTORY
        self._login_time: datetime | None = None
        digest = hashlib.sha256(self.username.lower().encode("utf-8")).hexdigest()[:16]
        self._identifier = f"linznetz_{digest}"

    # -------------------------------------------------------------- session

    def is_logged_in(self) -> bool:
        return self._login_time is not None

    def is_login_expired(self) -> bool:
        if self._login_time is None:
            return True
        return datetime.now(timezone.utc) - self._login_time >= SESSION_MAX_AGE

    def _ensure_session(self) -> None:
        if not self.is_logged_in() or self.is_login_expired():
            self.login()

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        try:
            response = self.session.request(
                method, url, timeout=REQUEST_TIMEOUT, **kwargs
            )
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"LINZ NETZ portal could not be reached: {err}"
            ) from err
        status = response.status_code
        if status in (401, 403):
            raise SmartmeterLoginError(
                f"LINZ NETZ rejected the login (HTTP {status})."
            )
        if status >= 500:
            raise SmartmeterConnectionError(
                f"LINZ NETZ portal answered HTTP {status}."
            )
        if status >= 400:
            raise SmartmeterQueryError(
                f"LINZ NETZ portal answered HTTP {status}."
            )
        return response

    def _open_portal(self) -> str:
        response = self._request("GET", PORTAL_URL)
        page = response.text or ""
        login = _LOGIN_FORM_RE.search(page)
        if login is None:
            return page

        action = unescape(login.group(1))
        response = self._request(
            "POST",
            action,
            data={"username": self.username, "password": self.password},
        )
        page = response.text or ""
        if _LOGIN_FORM_RE.search(page):
            raise SmartmeterLoginError(
                "LINZ NETZ rejected the username or password."
            )
        self._login_time = datetime.now(timezone.utc)
        return page

    def login(self):
        if not self.username or not self.password:
            raise SmartmeterLoginError(
                "LINZ NETZ needs the username and the password of the Serviceportal."
            )
        self.session.cookies.clear()
        self._login_time = None
        self._open_portal()
        if self._login_time is None:
            # The portal considered the existing session still valid. The
            # credentials could not be checked in that case.
            self._login_time = datetime.now(timezone.utc)
        return self

    # ---------------------------------------------------------- metering points

    def zaehlpunkte(self) -> list[dict[str, Any]]:
        self._ensure_session()
        return [
            {
                "zaehlpunkte": [
                    {
                        "zaehlpunktnummer": self._identifier,
                        "zaehlpunktName": "LINZ NETZ",
                        "zaehlpunktAnlagentyp": "Strom",
                        "geschaeftspartner": GRID_OPERATOR,
                        "device_model": DEVICE_MODEL,
                    }
                ]
            }
        ]

    # --------------------------------------------------------------- readings

    def _ajax(
        self,
        view_state: str,
        *,
        source: str,
        execute: str,
        render: str,
        fields: dict[str, str],
        event: str | None = None,
    ) -> str:
        data = {
            _FORM: _FORM,
            "jakarta.faces.ViewState": view_state,
            "jakarta.faces.partial.ajax": "true",
            "jakarta.faces.source": source,
            "jakarta.faces.partial.execute": execute,
            "jakarta.faces.partial.render": render,
            **fields,
        }
        if event is not None:
            data["jakarta.faces.behavior.event"] = event
        response = self._request(
            "POST", PORTAL_URL, data=data, headers=_AJAX_HEADERS
        )
        page = response.text or ""
        if _LOGIN_FORM_RE.search(page):
            raise SmartmeterLoginError(
                "LINZ NETZ ended the portal session while reading values."
            )
        return page

    def _fetch_csv(self, first_day: date, last_day: date) -> str:
        self._ensure_session()
        page = self._open_portal()
        view_state = _view_state(page)
        kind_field = _find(
            _KIND_FIELD_RE, page, "kind-field", "quarter-hour selection"
        )
        quarter = (
            re.search(
                f'name="{re.escape(kind_field)}"[^>]*value="{_QUARTER}"', page
            )
            is not None
            or re.search(
                f'value="{_QUARTER}"[^>]*name="{re.escape(kind_field)}"', page
            )
            is not None
        )
        kind = _QUARTER if quarter else _DAILY

        switched = self._ajax(
            view_state,
            source=kind_field,
            execute=kind_field,
            render=_FORM,
            event="change",
            fields={kind_field: kind},
        )
        view_state = _view_state(switched, view_state)
        fields = {
            kind_field: kind,
            f"{_FORM}:calendarFromRegion": first_day.strftime("%d.%m.%Y"),
            f"{_FORM}:calendarToRegion": last_day.strftime("%d.%m.%Y"),
        }
        if quarter:
            fields[
                _find(_UNIT_FIELD_RE, switched, "unit-field", "unit kWh")
            ] = "KWH"

        shown = self._ajax(
            view_state,
            source=_SHOW_BUTTON,
            execute=_FORM,
            render=f"{_FORM}:list",
            fields={**fields, _SHOW_BUTTON: _SHOW_BUTTON},
        )
        view_state = _view_state(shown, view_state)
        if _EXPORT_RE.search(shown) is None and _NO_DATA_RE.search(shown):
            return ""
        export = _find(_EXPORT_RE, shown, "export-link", "CSV export")

        response = self._request(
            "POST",
            PORTAL_URL,
            data={
                _FORM: _FORM,
                "jakarta.faces.ViewState": view_state,
                **fields,
                export: export,
            },
        )
        if ".csv" not in response.headers.get("Content-Disposition", "").lower():
            raise SmartmeterQueryError("LINZ NETZ did not deliver a CSV file.")
        return response.content.decode("utf-8-sig", errors="replace")

    def historical_data(
        self,
        zaehlpunktnummer: str,
        date_from: date | None = None,
        date_until: date | None = None,
    ) -> list[dict[str, Any]]:
        self._ensure_session()
        key = str(zaehlpunktnummer or "").strip()
        if key and key != self._identifier:
            raise SmartmeterQueryError(
                f"{key} is not a metering point of this LINZ NETZ account."
            )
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

        text = self._fetch_csv(first, last)
        if not text.strip():
            return []
        name = "LINZ NETZ"
        if is_daily_export(text):
            points = [
                (
                    local_midnight(start.astimezone(VIENNA).date()),
                    kwh * 1000,
                    "VALID",
                )
                for start, kwh, _hours in parse_daily_values(text)
                if first <= start.astimezone(VIENNA).date() <= last
            ]
            reading = daily_reading(
                zaehlpunkt=self._identifier,
                meter_name=name,
                points=points,
                obis="1-1:1.9.0",
                name="Energy Consumption Daily",
                history_start=history_start,
            )
            return [reading] if reading else []

        points = [
            (start, kwh * 1000, "VALID")
            for start, kwh in sorted(parse_quarter_hours(text).items())
            if first <= start.astimezone(VIENNA).date() <= last
        ]
        reading = interval_reading(
            zaehlpunkt=self._identifier,
            meter_name=name,
            points=points,
            interval_minutes=15,
            register="consumption",
            obis="1-1:1.9.0",
            name="Energy Consumption Interval",
            label="Consumption",
            history_start=history_start,
        )
        return [reading] if reading else []

    def consumptions(self) -> list[dict[str, Any]]:
        return []
