"""Tests of the Stromnetz Graz portal client with mocked HTTP responses."""
from __future__ import annotations

import base64
import json
import time
from datetime import date, datetime, time as dt_time, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from requests.structures import CaseInsensitiveDict

from custom_components.asm.api.client_stromnetzgraz import (
    StromnetzGrazClient,
    _ceil_quarter,
)
from custom_components.asm.api.errors import SmartmeterLoginError, SmartmeterQueryError
from custom_components.asm.api.reading_builders import VIENNA, local_midnight


def _response(status: int = 200, payload=None, content_type: str = "application/json") -> MagicMock:
    response = MagicMock(
        status_code=status,
        headers=CaseInsensitiveDict({"Content-Type": content_type}),
        text="",
    )
    response.json.return_value = payload
    return response


def _jwt(expiry: float) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": expiry}).encode())
        .rstrip(b"=")
        .decode()
    )
    return f"{header}.{payload}.signature"


def _client(*responses: MagicMock, points: dict | None = None) -> StromnetzGrazClient:
    client = StromnetzGrazClient("me@example.at", "pw")
    client._token = "token"
    client._token_exp = time.time() + 3600
    client._login_time = datetime.now(timezone.utc)
    if points is not None:
        client._points = points
    client.session.post = MagicMock(side_effect=list(responses))
    return client


def _point(opt_state: str) -> dict:
    return {
        "101": {
            "zaehlpunktnummer": "101",
            "zaehlpunktName": "Wohnung",
            "zaehlpunktAnlagentyp": "Strom",
            "meterPointID": 101,
            "optState": opt_state,
            "geschaeftspartner": "Stromnetz Graz GmbH & Co KG",
            "device_model": "Stromnetz Graz smart meter",
        }
    }


def _day() -> date:
    return datetime.now(VIENNA).date() - timedelta(days=2)


def test_login_stores_the_jwt_and_its_expiry() -> None:
    expiry = time.time() + 7200
    client = StromnetzGrazClient("me@example.at", "pw")
    client.session.post = MagicMock(
        return_value=_response(payload={"token": _jwt(expiry)})
    )

    client.login()

    assert client._token
    assert client._token_exp == pytest.approx(expiry, abs=1)
    assert client.is_logged_in()
    assert not client.is_login_expired()
    args, kwargs = client.session.post.call_args
    assert args[0].endswith("/api/login")
    assert kwargs["json"] == {"email": "me@example.at", "password": "pw"}


def test_login_rejection_is_a_login_error() -> None:
    client = StromnetzGrazClient("me@example.at", "wrong")
    client.session.post = MagicMock(
        return_value=_response(payload={"error": "invalid credentials"})
    )

    with pytest.raises(SmartmeterLoginError, match="invalid credentials"):
        client.login()


def test_login_html_is_a_login_error() -> None:
    client = StromnetzGrazClient("me@example.at", "wrong")
    response = _response(content_type="text/html")
    response.json.side_effect = ValueError("not JSON")
    client.session.post = MagicMock(return_value=response)

    with pytest.raises(SmartmeterLoginError, match="no JSON"):
        client.login()


def test_zaehlpunkte_lists_installations_and_meter_points() -> None:
    client = StromnetzGrazClient("me@example.at", "pw")
    client.session.post = MagicMock(
        side_effect=[
            _response(payload={"token": _jwt(time.time() + 3600)}),
            _response(
                payload=[
                    {
                        "installationID": 7,
                        "installationNumber": "INST-7",
                        "customerID": 3,
                        "customerNumber": "C-3",
                        "address": "Grazergasse 1",
                        "meterPoints": [
                            {
                                "meterPointID": 101,
                                "name": "Wohnung",
                                "shortName": "WH",
                                "optState": {"currentOptState": "OptIn"},
                            }
                        ],
                    }
                ]
            ),
        ]
    )
    client.login()

    points = client.zaehlpunkte()

    assert len(points) == 1
    info = points[0]["zaehlpunkte"][0]
    assert info["zaehlpunktnummer"] == "101"
    assert info["zaehlpunktName"] == "Wohnung"
    assert info["optState"] == "OptIn"
    assert info["installationNumber"] == "INST-7"
    assert info["customerNumber"] == "C-3"
    assert info["address"] == "Grazergasse 1"
    assert info["geschaeftspartner"] == "Stromnetz Graz GmbH & Co KG"
    # The listing is cached for the rest of the login.
    assert client.zaehlpunkte() == points
    assert client.session.post.call_count == 2


def test_quarter_hour_reading_uses_interval_start_and_statistic() -> None:
    day = _day()
    since = local_midnight(day).isoformat().replace("+00:00", "Z")
    first_start = local_midnight(day)
    first_end = first_start + timedelta(minutes=15)
    second_end = first_end + timedelta(minutes=15)
    invalid_end = second_end + timedelta(minutes=15)
    records = {
        "readings": [
            {
                "readTime": first_end.isoformat().replace("+00:00", "Z"),
                "readingValues": [
                    {"readingType": "CONSUMP", "readingState": "Valid", "value": 0.25}
                ],
            },
            {
                "readTime": second_end.isoformat().replace("+00:00", "Z"),
                "readingValues": [
                    {"readingType": "CONSUMP", "readingState": "Valid", "value": 0.5}
                ],
            },
            {
                "readTime": invalid_end.isoformat().replace("+00:00", "Z"),
                "readingValues": [
                    {"readingType": "CONSUMP", "readingState": "Estimated", "value": 9.0}
                ],
            },
        ]
    }
    client = _client(
        _response(payload={"readingsAvailableSince": since}),
        _response(payload=records),
        points=_point("OptIn"),
    )

    readings = client.historical_data("101", date_from=day, date_until=day)

    assert len(readings) == 1
    reading = readings[0]
    assert reading["statistic_id"] == "asm:101_consumption"
    assert reading["einheit"] == "Wh"
    assert reading["interval_minutes"] == 15
    assert reading["history_start"] == day.isoformat()
    assert [item["start"] for item in reading["intervals"]] == [
        first_start.isoformat(),
        (first_start + timedelta(minutes=15)).isoformat(),
    ]
    assert [item["wh"] for item in reading["intervals"]] == [250.0, 500.0]
    assert reading["data_until"] == second_end.isoformat()
    assert reading["messwerte"] == []


def test_daily_opt_middle_returns_a_daily_reading() -> None:
    day = _day()
    since = local_midnight(day).isoformat().replace("+00:00", "Z")
    record_time = datetime.combine(day, dt_time(12), VIENNA).astimezone(timezone.utc)
    client = _client(
        _response(payload={"readingsAvailableSince": since}),
        _response(
            payload={
                "readings": [
                    {
                        "readTime": record_time.isoformat().replace("+00:00", "Z"),
                        "readingValues": [
                            {
                                "readingType": "CONSUMP",
                                "readingState": "Valid",
                                "value": 1.5,
                            }
                        ],
                    }
                ]
            }
        ),
        points=_point("OptMiddle"),
    )

    readings = client.historical_data("101", date_from=day, date_until=day)

    assert len(readings) == 1
    assert readings[0]["wertetyp"] == "DAY"
    assert "statistic_id" not in readings[0]
    assert readings[0]["messwerte"][0]["messwert"] == 1500.0


def test_opt_out_returns_no_readings_without_a_request() -> None:
    client = _client(points=_point("OptOut"))

    assert client.historical_data("101") == []
    client.session.post.assert_not_called()


def test_expired_token_logs_in_again_before_the_request() -> None:
    client = StromnetzGrazClient("me@example.at", "pw")
    client._token = "old"
    client._token_exp = 0
    client.session.post = MagicMock(
        side_effect=[
            _response(payload={"token": _jwt(time.time() + 3600)}),
            _response(
                payload=[
                    {
                        "installationID": 1,
                        "meterPoints": [{"meterPointID": 101, "optState": {}}],
                    }
                ]
            ),
        ]
    )

    points = client.zaehlpunkte()

    assert points[0]["zaehlpunkte"][0]["zaehlpunktnummer"] == "101"
    assert client.session.post.call_count == 2
    assert client.session.post.call_args_list[0].args[0].endswith("/api/login")


def test_a_configured_metering_point_selection_filters_the_listing() -> None:
    client = _client(points=_point("OptIn"))
    client.metering_points = ("999",)

    assert client.zaehlpunkte() == []
    assert set(client.describe_metering_points()) == {"101"}

    client.metering_points = ("101",)
    listed = client.zaehlpunkte()
    assert [info["zaehlpunktnummer"] for info in listed[0]["zaehlpunkte"]] == ["101"]


def test_unknown_metering_point_is_refused() -> None:
    client = _client(points=_point("OptIn"))

    with pytest.raises(SmartmeterQueryError, match="not a metering point"):
        client.historical_data("999")


def test_readings_available_since_is_rounded_up_to_a_quarter() -> None:
    moment = datetime(2026, 1, 2, 3, 7, 30, tzinfo=timezone.utc)
    assert _ceil_quarter(moment) == datetime(2026, 1, 2, 3, 15, tzinfo=timezone.utc)
    exact = datetime(2026, 1, 2, 3, 15, tzinfo=timezone.utc)
    assert _ceil_quarter(exact) == exact
