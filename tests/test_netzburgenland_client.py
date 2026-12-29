"""Tests of the Netz Burgenland (enVIEW) client with mocked API responses."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from custom_components.asm.api.client_netzburgenland import NetzBurgenlandClient
from custom_components.asm.api.errors import SmartmeterLoginError, SmartmeterQueryError
from custom_components.asm.api.reading_builders import VIENNA, local_midnight

METER = "AT0090000000000000000000000000001"


def _response(status: int = 200, payload=None) -> MagicMock:
    response = MagicMock(status_code=status, text=json.dumps(payload) if payload is not None else "")
    response.json.return_value = payload
    return response


def _account(values: list[dict], *, category: str = "Electricity") -> dict:
    return {
        "success": True,
        "data": {
            "linkedAccounts": [
                {
                    "identifier": "ACC-1",
                    "token": "Bearer account-token",
                    "operModesAtMeterPts": [
                        {
                            "meteringPointIdentifier": METER,
                            "category": category,
                            "address": {
                                "street": "Hauptstraße",
                                "houseNumber": "1",
                                "postalCode": "7000",
                                "city": "Eisenstadt",
                            },
                            "valueIdentifiers": values,
                        }
                    ],
                }
            ]
        },
    }


def _value_ids(q15: str = "1-0:1.8.0*H15", daily: str = "1-0:1.8.0*H24") -> list[dict]:
    return [
        {
            "identifier": q15,
            "measuringIntervalSeconds": 900,
            "type": "MeterReadingSequence",
        },
        {
            "identifier": daily,
            "measuringIntervalSeconds": 86400,
            "type": "MeterReadingSequence",
        },
    ]


def _client(*responses: MagicMock) -> NetzBurgenlandClient:
    client = NetzBurgenlandClient("user@example.at", "pw")
    client._accounts = [{"identifier": "ACC-1", "token": "Bearer account-token"}]
    client._login_time = datetime.now(timezone.utc)
    client.session.post = MagicMock(return_value=_response(payload=_account(_value_ids())))
    client.session.get = MagicMock(side_effect=list(responses))
    # Rebuild the metering point details like a successful login does.
    client.login()
    client.session.get = MagicMock(side_effect=list(responses))
    return client


def test_login_lists_metering_points_and_builds_device_info() -> None:
    client = NetzBurgenlandClient("user@example.at", "pw")
    client.session.post = MagicMock(return_value=_response(payload=_account(_value_ids())))

    client.login()
    points = client.zaehlpunkte()

    assert points[0]["zaehlpunkte"][0]["zaehlpunktnummer"] == METER
    assert points[0]["zaehlpunkte"][0]["zaehlpunktName"] == "Hauptstraße 1, 7000 Eisenstadt"
    assert points[0]["zaehlpunkte"][0]["zaehlpunktAnlagentyp"] == "Strom"
    assert client.is_logged_in()
    assert not client.is_login_expired()
    assert client._point_accounts[METER] == "ACC-1"


def test_login_rejects_wrong_credentials() -> None:
    client = NetzBurgenlandClient("user@example.at", "wrong")
    client.session.post = MagicMock(
        return_value=_response(
            status=401,
            payload={
                "success": False,
                "message": json.dumps(
                    {"errorCode": "ErrCodeUserPasswordInvalid", "status": 401}
                ),
            },
        )
    )

    with pytest.raises(SmartmeterLoginError, match="username or password"):
        client.login()


def test_login_asks_for_a_new_password() -> None:
    client = NetzBurgenlandClient("user@example.at", "pw")
    client.session.post = MagicMock(
        return_value=_response(
            payload={"success": True, "mustChangePassword": True, "data": {}}
        )
    )

    with pytest.raises(SmartmeterLoginError, match="new password"):
        client.login()


def test_quarter_hour_values_become_intervals_with_a_statistic() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    first_start = local_midnight(day)
    second_start = first_start + timedelta(minutes=15)
    payload = [
        {
            "valueIdentifier": "1-0:1.8.0*H15",
            "data": [
                {
                    "startTimestamp": first_start.isoformat().replace("+00:00", "Z"),
                    "endTimestamp": second_start.isoformat().replace("+00:00", "Z"),
                    "value": 0.25,
                    "status": "VALID",
                },
                {
                    "startTimestamp": second_start.isoformat().replace("+00:00", "Z"),
                    "endTimestamp": (second_start + timedelta(minutes=15)).isoformat().replace("+00:00", "Z"),
                    "value": 0.5,
                    "status": "VALID",
                },
            ],
        }
    ]
    client = _client(_response(payload=payload))

    readings = client.historical_data(METER, date_from=day, date_until=day)

    assert len(readings) == 1
    reading = readings[0]
    assert reading["obisCode"] == "1-1:1.9.0"
    assert reading["statistic_id"] == "asm:at0090000000000000000000000000001_consumption"
    assert reading["wertetyp"] == "QUARTER_HOUR"
    assert [item["wh"] for item in reading["intervals"]] == [250.0, 500.0]
    assert [item["start"] for item in reading["intervals"]] == [
        first_start.isoformat(),
        second_start.isoformat(),
    ]
    assert reading["data_until"] == (second_start + timedelta(minutes=15)).isoformat()
    params = client.session.get.call_args.kwargs["params"]
    assert params["timeParameter"] == "original"
    assert params["meteringPointIdentifier"] == METER
    assert params["valueIdentifier"] == "1-0:1.8.0*H15"
    headers = client.session.get.call_args.kwargs["headers"]
    assert headers["Authorization"] == "Bearer account-token"


def test_feed_in_is_returned_as_a_production_reading() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    start = local_midnight(day)
    payload = [
        {
            "valueIdentifier": "1-0:2.8.0*H15",
            "data": [
                {
                    "startTimestamp": start.isoformat().replace("+00:00", "Z"),
                    "value": 1.0,
                    "status": "VALID",
                }
            ],
        }
    ]
    client = _client(_response(payload=payload))
    client._flows[METER] = {
        "feedin": {"q15": "1-0:2.8.0*H15", "daily": [], "type": "MeterReadingSequence"}
    }

    readings = client.historical_data(METER, date_from=day, date_until=day)

    assert len(readings) == 1
    assert readings[0]["obisCode"] == "1-1:2.9.0"
    assert readings[0]["statistic_id"].endswith("_production")
    assert readings[0]["intervals"][0]["wh"] == 1000.0


def test_daily_values_are_used_without_quarter_hours() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    start = local_midnight(day)
    payload = [
        {
            "valueIdentifier": "1-0:1.8.0*H24",
            "data": [
                {
                    "startTimestamp": start.isoformat().replace("+00:00", "Z"),
                    "value": 2.5,
                    "status": "VALID",
                }
            ],
        }
    ]
    client = _client(_response(payload=payload))
    client._flows[METER] = {
        "consumption": {"q15": None, "daily": ["1-0:1.8.0*H24"], "type": "MeterReadingSequence"}
    }

    readings = client.historical_data(METER, date_from=day, date_until=day)

    assert len(readings) == 1
    assert readings[0]["wertetyp"] == "DAY"
    assert "statistic_id" not in readings[0]
    assert readings[0]["messwerte"][0]["messwert"] == 2500.0
    assert client.session.get.call_args.kwargs["params"]["timeParameter"] == "daily"


def test_expired_token_logs_in_again_once() -> None:
    client = NetzBurgenlandClient("user@example.at", "pw")
    client._accounts = [{"identifier": "ACC-1", "token": "Bearer old"}]
    client._login_time = datetime.now(timezone.utc)
    client._build_points()
    client.session.get = MagicMock(
        side_effect=[
            _response(status=401, payload={"message": "expired"}),
            _response(payload=[]),
        ]
    )
    client.session.post = MagicMock(return_value=_response(payload=_account(_value_ids())))

    assert client._get("api/x", {}, "ACC-1") == []
    assert client.session.post.call_count == 1
    assert client.session.get.call_count == 2


def test_a_configured_metering_point_selection_filters_the_listing() -> None:
    client = _client()
    client.metering_points = ("AT0000000000000000000000000000000",)

    assert client.zaehlpunkte() == []
    assert set(client.describe_metering_points()) == {METER}

    client.metering_points = (METER,)
    listed = client.zaehlpunkte()
    assert [info["zaehlpunktnummer"] for info in listed[0]["zaehlpunkte"]] == [METER]


def test_unknown_metering_point_is_refused() -> None:
    client = _client()

    with pytest.raises(SmartmeterQueryError, match="not a metering point"):
        client.historical_data("AT0000000000000000000000000000000")
