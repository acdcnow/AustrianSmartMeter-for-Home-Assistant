"""Stromnetz Graz web portal client (unofficial JSON API).

The Graz portal does not publish an API description. The endpoints and payloads
follow the community clients ``dreautall/stromnetzgraz`` and
``mgorfer/ha-stromnetz-graz-smartmeter``:

* ``POST login`` with ``{email, password}`` returns a JWT.
* ``POST getInstallations`` lists installations and their meter points.
* ``POST getMeterReadingMetaData`` names the first reading the portal has.
* ``POST getMeterReading`` returns either quarter-hourly values (opt-in) or
  daily values (opt-middle), in kWh. Timestamps are UTC and name the end of a
  quarter hour.
"""
from __future__ import annotations

import base64
import json
import logging
import time
from datetime import date, datetime, timedelta, timezone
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

API_URL = "https://webportal.stromnetz-graz.at/api/"
REQUEST_TIMEOUT = 30
QUARTER = timedelta(minutes=15)
DEFAULT_REREAD_DAYS = 4
REQUEST_CHUNK = timedelta(days=31)
USER_AGENT = "AustriaSmartmeter-HASS/1.5 (+https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant)"

GRID_OPERATOR = "Stromnetz Graz GmbH & Co KG"
DEVICE_MODEL = "Stromnetz Graz smart meter"


def _jwt_expiry(token: str) -> float:
    """Return the expiry from a JWT without verifying its signature."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
        return float(data.get("exp") or 0.0)
    except (IndexError, TypeError, ValueError):
        return 0.0


def _ceil_quarter(moment: datetime) -> datetime:
    """Round up to the next quarter hour, as the portal refuses earlier starts."""
    floored = moment.replace(
        minute=moment.minute - moment.minute % 15, second=0, microsecond=0
    )
    return floored if floored == moment else floored + QUARTER


def _floor_quarter(moment: datetime) -> datetime:
    return moment.replace(
        minute=moment.minute - moment.minute % 15, second=0, microsecond=0
    )


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def _current_opt_state(meter_point: dict[str, Any]) -> str:
    state = meter_point.get("optState")
    if isinstance(state, dict):
        return str(state.get("currentOptState") or "")
    return str(state or "")


class StromnetzGrazClient(SmartmeterClient):
    """Client for the Stromnetz Graz customer web portal."""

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
        self.session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Content-Type": "application/json; charset=utf-8",
            }
        )
        self.reread_days = limit_reread_days(reread_days, DEFAULT_REREAD_DAYS)
        self.history = history if history in HISTORY_CHOICES else DEFAULT_HISTORY
        self.metering_points = normalise_metering_points(metering_points)
        self._token: str | None = None
        self._token_exp = 0.0
        self._login_time: datetime | None = None
        self._points: dict[str, dict[str, Any]] | None = None
        self._since: dict[str, datetime | None] = {}

    # -------------------------------------------------------------- session

    def is_logged_in(self) -> bool:
        return bool(self._token)

    def is_login_expired(self) -> bool:
        if not self._token:
            return True
        return time.time() >= self._token_exp - 60

    def _ensure_session(self) -> None:
        if not self.is_logged_in() or self.is_login_expired():
            self.login()

    def _request(
        self, path: str, payload: dict[str, Any], *, auth: bool = True, retry: bool = True
    ) -> Any:
        if auth:
            self._ensure_session()
        headers: dict[str, str] = {}
        if auth and self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            response = self.session.post(
                API_URL + path, json=payload, headers=headers, timeout=REQUEST_TIMEOUT
            )
        except requests.exceptions.RequestException as err:
            raise SmartmeterConnectionError(
                f"Stromnetz Graz portal could not be reached: {err}"
            ) from err

        status = response.status_code
        if status in (401, 403) and auth and retry:
            self._token = None
            self._login_time = None
            self._points = None
            self._since.clear()
            return self._request(path, payload, auth=auth, retry=False)
        if status in (401, 403):
            raise SmartmeterLoginError(
                f"Stromnetz Graz rejected the login (HTTP {status})."
            )
        if status >= 500:
            raise SmartmeterConnectionError(
                f"Stromnetz Graz portal answered HTTP {status} for {path}."
            )
        if status != 200:
            raise SmartmeterQueryError(
                f"Stromnetz Graz portal answered HTTP {status} for {path}."
            )

        try:
            return response.json()
        except ValueError as err:
            if path == "login":
                raise SmartmeterLoginError(
                    "Stromnetz Graz rejected the login (no JSON response)."
                ) from err
            raise SmartmeterQueryError(
                f"Stromnetz Graz portal returned no JSON for {path}."
            ) from err

    def login(self):
        if not self.username or not self.password:
            raise SmartmeterLoginError(
                "Stromnetz Graz needs the e-mail address and the password of the customer portal."
            )
        data = self._request(
            "login",
            {"email": self.username, "password": self.password},
            auth=False,
        )
        if not isinstance(data, dict) or not data.get("token"):
            message = data.get("error") if isinstance(data, dict) else None
            raise SmartmeterLoginError(message or "Stromnetz Graz login failed.")
        self._token = str(data["token"])
        self._token_exp = _jwt_expiry(self._token) or (time.time() + 3600)
        self._login_time = datetime.now(timezone.utc)
        self._points = None
        self._since.clear()
        return self

    # ---------------------------------------------------------- metering points

    def _discover_points(self) -> dict[str, dict[str, Any]]:
        if self._points is not None:
            return self._points
        data = self._request("getInstallations", {})
        if not isinstance(data, list):
            raise SmartmeterQueryError(
                "Stromnetz Graz getInstallations returned an unexpected response."
            )
        points: dict[str, dict[str, Any]] = {}
        for installation in data:
            if not isinstance(installation, dict):
                continue
            for meter_point in installation.get("meterPoints") or []:
                if not isinstance(meter_point, dict):
                    continue
                meter_id = meter_point.get("meterPointID")
                if meter_id is None:
                    continue
                key = str(meter_id)
                name = (
                    str(meter_point.get("name") or "").strip()
                    or str(meter_point.get("shortName") or "").strip()
                    or f"Stromnetz Graz {key}"
                )
                opt_state = _current_opt_state(meter_point)
                points[key] = {
                    "zaehlpunktnummer": key,
                    "zaehlpunktName": name,
                    "zaehlpunktAnlagentyp": "Strom",
                    "meterPointID": meter_id,
                    "meterPointName": str(meter_point.get("name") or "").strip(),
                    "meterPointShortName": str(meter_point.get("shortName") or "").strip(),
                    "optState": opt_state,
                    "installationID": installation.get("installationID"),
                    "installationNumber": installation.get("installationNumber"),
                    "customerID": installation.get("customerID"),
                    "customerNumber": installation.get("customerNumber"),
                    "address": str(installation.get("address") or "").strip(),
                    "geschaeftspartner": GRID_OPERATOR,
                    "device_model": DEVICE_MODEL,
                }
        self._points = points
        return points

    def describe_metering_points(self) -> dict[str, dict[str, Any]]:
        """Return the cached metering points without making a request."""
        return dict(self._points or {})

    def zaehlpunkte(self) -> list[dict[str, Any]]:
        points = self._discover_points()
        if not points:
            return []
        selected = [
            info
            for key, info in points.items()
            if metering_point_selected(key, self.metering_points)
        ]
        return [{"zaehlpunkte": selected}] if selected else []

    # --------------------------------------------------------------- readings

    def _readings_since(self, meter_point_id: Any, key: str) -> datetime | None:
        if key in self._since:
            return self._since[key]
        data = self._request(
            "getMeterReadingMetaData", {"meterPointId": meter_point_id}
        )
        raw = data.get("readingsAvailableSince") if isinstance(data, dict) else None
        since = parse_timestamp(raw)
        if since is not None:
            since = _ceil_quarter(since)
        self._since[key] = since
        return since

    def _fetch_raw(
        self,
        meter_point_id: Any,
        start: datetime,
        end: datetime,
        interval: str,
    ) -> list[dict[str, Any]]:
        payload = {
            "unitOfConsump": "KWH",
            "interval": interval,
            "meterPointId": meter_point_id,
            "fromDate": start.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
            "toDate": end.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
        }
        data = self._request("getMeterReading", payload)
        if not isinstance(data, dict):
            raise SmartmeterQueryError(
                "Stromnetz Graz getMeterReading returned an unexpected response."
            )
        readings = data.get("readings") or []
        return [item for item in readings if isinstance(item, dict)]

    @staticmethod
    def _quarter_points(
        records: list[dict[str, Any]], start: datetime, end: datetime
    ) -> list[tuple[datetime, float, str]]:
        points: list[tuple[datetime, float, str]] = []
        for record in records:
            end_time = parse_timestamp(record.get("readTime"))
            if end_time is None:
                continue
            for value in record.get("readingValues") or []:
                if not isinstance(value, dict):
                    continue
                if value.get("readingType") != "CONSUMP":
                    continue
                status = normalize_status(value.get("readingState"))
                if status != "VALID":
                    continue
                wh = energy_to_wh(value.get("value"), "kWh")
                if wh is None:
                    continue
                start_time = end_time - QUARTER
                if start_time < start or start_time >= end:
                    continue
                points.append((start_time, wh, "VALID"))
        return points

    @staticmethod
    def _daily_points(
        records: list[dict[str, Any]], start: datetime, end: datetime
    ) -> list[tuple[datetime, float, str]]:
        points: list[tuple[datetime, float, str]] = []
        for record in records:
            moment = parse_timestamp(record.get("readTime"))
            if moment is None:
                continue
            day = moment.astimezone(VIENNA).date()
            start_of_day = local_midnight(day)
            if start_of_day < start or start_of_day >= end:
                continue
            for value in record.get("readingValues") or []:
                if not isinstance(value, dict):
                    continue
                if value.get("readingType") != "CONSUMP":
                    continue
                status = normalize_status(value.get("readingState"))
                if status != "VALID":
                    continue
                wh = energy_to_wh(value.get("value"), "kWh")
                if wh is None:
                    continue
                points.append((start_of_day, wh, "VALID"))
        return points

    def _fetch_period(
        self,
        meter_point_id: Any,
        interval: str,
        start: datetime,
        end: datetime,
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        cursor = start
        while cursor < end:
            chunk_end = min(cursor + REQUEST_CHUNK, end)
            records.extend(
                self._fetch_raw(meter_point_id, cursor, chunk_end, interval)
            )
            cursor = chunk_end
        return records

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
        points = self._discover_points()
        info = points.get(key)
        if info is None:
            raise SmartmeterQueryError(
                f"{key} is not a metering point of this Stromnetz Graz account."
            )
        opt_state = str(info.get("optState") or "")
        if opt_state not in ("OptIn", "OptMiddle"):
            LOGGER.debug(
                "Stromnetz Graz: metering point %s has opt state %s; no values available",
                key,
                opt_state or "(none)",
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

        meter_point_id = info.get("meterPointID", key)
        since = self._readings_since(meter_point_id, key)
        portal_latest = (
            since.astimezone(VIENNA).date()
            if since is not None
            else _years_before(today, 3)
        )
        history_start = history_start_for(
            today, self.history, self.reread_days, portal_latest
        )
        if first < history_start:
            first = history_start
        if first > last:
            return []

        start = local_midnight(first)
        end = local_midnight(last + timedelta(days=1))
        if since is not None and start < since:
            start = since
        now_quarter = _floor_quarter(datetime.now(timezone.utc))
        if end > now_quarter:
            end = now_quarter
        if start >= end:
            return []

        name = str(info.get("zaehlpunktName") or key)
        if opt_state == "OptIn":
            records = self._fetch_period(meter_point_id, "QuarterHourly", start, end)
            quarter_points = self._quarter_points(records, start, end)
            reading = interval_reading(
                zaehlpunkt=key,
                meter_name=name,
                points=quarter_points,
                interval_minutes=15,
                register="consumption",
                obis="1-1:1.9.0",
                name="Energy Consumption Interval",
                label="Consumption",
                history_start=history_start,
            )
        else:
            records = self._fetch_period(meter_point_id, "Daily", start, end)
            daily_points = self._daily_points(records, start, end)
            reading = daily_reading(
                zaehlpunkt=key,
                meter_name=name,
                points=daily_points,
                obis="1-1:1.9.0",
                name="Energy Consumption Daily",
                history_start=history_start,
            )
        return [reading] if reading else []

    def consumptions(self) -> list[dict[str, Any]]:
        return []
