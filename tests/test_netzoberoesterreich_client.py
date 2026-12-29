"""Tests of the Netz Oberösterreich eService client with mocked API responses."""
from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from requests.structures import CaseInsensitiveDict

from custom_components.asm.api.client_netzoberoesterreich import (
    DASHBOARD_URL,
    POD_DETAIL_URL,
    PROFILE_URL,
    NetzOberoesterreichClient,
    _login_action,
)
from custom_components.asm.api.errors import (
    SmartmeterLoginError,
    SmartmeterQueryError,
)
from custom_components.asm.api.reading_builders import VIENNA, local_midnight

MPAN = "AT0031000000000000000000000000000"
LOGIN_ACTION = (
    "https://login.netzooe.at/realms/ng/login-actions/authenticate?session_code=mocked"
)
LOGIN_PAGE = (
    '<html><script>const kcContext = {"url": {"loginAction": '
    '"https:\\/\\/login.netzooe.at\\/realms\\/ng\\/login-actions\\/authenticate?session_code=mocked"}};'
    "</script></html>"
)
CALLBACK = "https://eservice.netzooe.at/app/portal/dashboard#session_state=mocked&code=mocked-code"


def _jwt(expiry: float) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"none"}').rstrip(b"=").decode()
    payload = (
        base64.urlsafe_b64encode(json.dumps({"exp": expiry}).encode())
        .rstrip(b"=")
        .decode()
    )
    return f"{header}.{payload}.signature"


def _response(
    status: int = 200,
    payload=None,
    *,
    text: str = "",
    headers: dict | None = None,
    cookies: dict | None = None,
) -> MagicMock:
    response = MagicMock(
        status_code=status,
        text=text or (json.dumps(payload) if payload is not None else ""),
        headers=CaseInsensitiveDict(headers or {}),
        cookies=cookies or {},
    )
    response.json.return_value = payload
    return response


def _logged_in(*responses: MagicMock) -> NetzOberoesterreichClient:
    client = NetzOberoesterreichClient("me", "pw")
    client._token = "access"
    client._token_exp = time.time() + 3600
    client._xsrf = "xsrf"
    client._login_time = datetime.now(timezone.utc)
    client.session.request = MagicMock(side_effect=list(responses))
    return client


def _pod_detail(branch: str = "STROM") -> dict:
    return {
        "meterPointAdministrationNumber": MPAN,
        "branch": branch,
        "smartMeterActive": True,
        "actualMeter": "12345678",
        "description": "Wohnung",
        "address": {"street": "Linzer Straße", "housenumber": "2", "postcode": "4020", "city": "Linz"},
        "supplier": {"name": "Energie AG"},
        "contracts": [
            {
                "contractNumber": "C-1",
                "active": True,
                "contractAccount": {"contractAccountNumber": "ACC-1"},
            }
        ],
    }


def _dashboard() -> dict:
    return {"businessPartners": [{"businessPartnerNumber": "BP-1"}], "podList": [{"pod": MPAN, "podActive": True}]}


def test_login_runs_the_keycloak_pkce_flow_and_keeps_the_xsrf_token() -> None:
    token = _jwt(time.time() + 3600)
    client = NetzOberoesterreichClient("me", "pw")
    client.session.request = MagicMock(
        side_effect=[
            _response(text=LOGIN_PAGE),
            _response(status=302, headers={"Location": CALLBACK}),
            _response(payload={"access_token": token, "expires_in": 3600}),
            _response(payload={"authenticated": True}, cookies={"XSRF-TOKEN": "mocked-xsrf"}),
        ]
    )

    client.login()

    assert client._token == token
    assert client._xsrf == "mocked-xsrf"
    assert client.is_logged_in()
    assert not client.is_login_expired()
    calls = client.session.request.call_args_list
    assert calls[0].args[0] == "GET"
    params = calls[0].kwargs["params"]
    assert params["client_id"] == "e-portal"
    assert params["code_challenge_method"] == "S256"
    assert params["redirect_uri"] == "https://eservice.netzooe.at/app/portal/dashboard"
    assert calls[1].args[1] == LOGIN_ACTION
    assert calls[1].kwargs["data"]["username"] == "me"
    assert calls[1].kwargs["data"]["password"] == "pw"
    token_data = calls[2].kwargs["data"]
    assert token_data["grant_type"] == "authorization_code"
    assert token_data["code"] == "mocked-code"
    assert token_data["code_verifier"]
    assert calls[3].kwargs["headers"]["Authorization"] == f"Bearer {token}"


def test_login_rejection_is_a_login_error() -> None:
    client = NetzOberoesterreichClient("me", "wrong")
    client.session.request = MagicMock(
        side_effect=[_response(text=LOGIN_PAGE), _response(text=LOGIN_PAGE)]
    )

    with pytest.raises(SmartmeterLoginError, match="rejected"):
        client.login()


def test_login_page_with_a_foreign_action_is_refused() -> None:
    with pytest.raises(SmartmeterQueryError, match="unexpected host"):
        _login_action('{"loginAction": "https://other.invalid/login"}')


def test_discovery_reads_dashboard_and_pod_detail() -> None:
    client = _logged_in(_response(payload=_dashboard()), _response(payload=_pod_detail()))

    points = client.zaehlpunkte()

    assert len(points) == 1
    info = points[0]["zaehlpunkte"][0]
    assert info["zaehlpunktnummer"] == MPAN
    assert info["contractAccountNumber"] == "ACC-1"
    assert info["branch"] == "STROM"
    assert info["zaehlpunktName"] == "Wohnung"
    assert info["lieferant"] == "Energie AG"
    assert client.zaehlpunkte() is not points
    assert client.session.request.call_count == 2
    assert client.session.request.call_args_list[0].args[1] == DASHBOARD_URL
    assert client.session.request.call_args_list[1].args[1].startswith(
        f"{POD_DETAIL_URL}/{MPAN}"
    )


def test_a_configured_metering_point_selection_filters_the_listing() -> None:
    client = _logged_in(_response(payload=_dashboard()), _response(payload=_pod_detail()))
    client.metering_points = ("AT0000000000000000000000000000000",)

    assert client.zaehlpunkte() == []
    assert set(client.describe_metering_points()) == {MPAN}

    client.metering_points = (MPAN,)
    listed = client.zaehlpunkte()
    assert [info["zaehlpunktnummer"] for info in listed[0]["zaehlpunkte"]] == [MPAN]


def test_profile_values_become_intervals_with_a_statistic() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    first = local_midnight(day)
    second = first + timedelta(minutes=15)
    third = second + timedelta(minutes=15)
    profile = [
        {
            "type": "ACTIVE_CURRENT",
            "profileValues": [
                {"datetime": first.isoformat().replace("+00:00", "Z"), "value": 0.25, "status": "VALID"},
                {"datetime": second.isoformat().replace("+00:00", "Z"), "value": 0.5, "status": "CALCULATED"},
                {"datetime": third.isoformat().replace("+00:00", "Z"), "value": 0.3, "status": "MISSING"},
            ],
        }
    ]
    client = _logged_in(_response(payload=_dashboard()), _response(payload=_pod_detail()))
    client.zaehlpunkte()
    client.session.request = MagicMock(side_effect=[_response(payload=profile)])

    readings = client.historical_data(MPAN, date_from=day, date_until=day)

    assert len(readings) == 1
    reading = readings[0]
    assert reading["obisCode"] == "1-1:1.9.0"
    assert reading["statistic_id"] == f"asm:{MPAN.lower()}_consumption"
    assert reading["wertetyp"] == "QUARTER_HOUR"
    assert [item["wh"] for item in reading["intervals"]] == [250.0, 500.0]
    assert [item["status"] for item in reading["intervals"]] == ["VALID", "ESTIMATED"]
    assert reading["data_until"] == (third).isoformat()
    call = client.session.request.call_args
    assert call.args[0] == "POST"
    assert call.args[1] == PROFILE_URL
    pods = call.kwargs["json"]["pods"][0]
    assert pods["contractAccountNumber"] == "ACC-1"
    assert pods["meterPointAdministrationNumber"] == MPAN
    assert pods["type"] == "ACTIVE_CURRENT"
    assert pods["timerange"] == {"from": day.isoformat(), "to": day.isoformat()}
    assert call.kwargs["headers"]["X-XSRF-TOKEN"] == "xsrf"


def test_profile_response_wrapped_in_data_is_understood() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    start = local_midnight(day)
    profile = {
        "data": [
            {
                "profileValues": [
                    {"datetime": start.isoformat().replace("+00:00", "Z"), "value": 1.0, "status": "VALID"}
                ]
            }
        ]
    }
    client = _logged_in(_response(payload=_dashboard()), _response(payload=_pod_detail()))
    client.zaehlpunkte()
    client.session.request = MagicMock(side_effect=[_response(payload=profile)])

    readings = client.historical_data(MPAN, date_from=day, date_until=day)

    assert readings[0]["intervals"][0]["wh"] == 1000.0


def test_daily_profile_values_fall_back_to_a_daily_reading() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    next_day = day + timedelta(days=1)
    profile = [
        {
            "profileValues": [
                {"datetime": local_midnight(day).isoformat().replace("+00:00", "Z"), "value": 1.0, "status": "VALID"},
                {"datetime": local_midnight(next_day).isoformat().replace("+00:00", "Z"), "value": 2.0, "status": "VALID"},
            ]
        }
    ]
    client = _logged_in(_response(payload=_dashboard()), _response(payload=_pod_detail()))
    client.zaehlpunkte()
    client.session.request = MagicMock(side_effect=[_response(payload=profile)])

    readings = client.historical_data(MPAN, date_from=day, date_until=next_day)

    assert len(readings) == 1
    assert readings[0]["wertetyp"] == "DAY"
    assert "statistic_id" not in readings[0]
    assert [item["messwert"] for item in readings[0]["messwerte"]] == [1000.0, 2000.0]


def test_gas_pod_uses_the_gas_profile_type() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    start = local_midnight(day)
    profile = [
        {
            "profileValues": [
                {"datetime": start.isoformat().replace("+00:00", "Z"), "value": 1.0, "status": "VALID"},
                {"datetime": (start + timedelta(minutes=15)).isoformat().replace("+00:00", "Z"), "value": 2.0, "status": "VALID"},
            ]
        }
    ]
    client = _logged_in(_response(payload=_dashboard()), _response(payload=_pod_detail("GAS")))
    client.zaehlpunkte()
    client.session.request = MagicMock(side_effect=[_response(payload=profile)])

    readings = client.historical_data(MPAN, date_from=day, date_until=day)

    assert readings[0]["obisCode"] == "7-0:3.0.0"
    assert readings[0]["statistic_id"].endswith("_gas_consumption")
    assert client.session.request.call_args.kwargs["json"]["pods"][0]["type"] == "GAS_IN_KWH"


def test_expired_access_token_logs_in_again_once() -> None:
    token = _jwt(time.time() + 3600)
    client = _logged_in(
        _response(text=LOGIN_PAGE),
        _response(status=302, headers={"Location": CALLBACK}),
        _response(payload={"access_token": token}),
        _response(payload={"authenticated": True}, cookies={"XSRF-TOKEN": "new-xsrf"}),
        _response(payload=_dashboard()),
        _response(payload=_pod_detail()),
    )
    client._token_exp = 0

    points = client.zaehlpunkte()

    assert points[0]["zaehlpunkte"][0]["zaehlpunktnummer"] == MPAN
    assert client._xsrf == "new-xsrf"
    assert client.session.request.call_count == 6
