"""Tests of the Wiener Netze portal and official API clients."""
from __future__ import annotations

import logging
import time
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib import parse

import pytest

from custom_components.asm.api import client_wn as module
from custom_components.asm.api import constants as api_const
from custom_components.asm.api.client import get_client
from custom_components.asm.api.client_wn import (
    WienerNetzeClient,
    WienerNetzeOfficialClient,
)
from custom_components.asm.api.errors import (
    SmartmeterConnectionError,
    SmartmeterLoginError,
    SmartmeterNotFoundError,
    SmartmeterQueryError,
    SmartmeterRateLimitError,
)
from custom_components.asm.api.reading_builders import VIENNA, local_midnight

TODAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 9, 0, tzinfo=VIENNA)
ZP = "AT0010000000000000001000015145436"
OTHER = "AT0010000000000000001000015145437"
CUSTOMER = "1234567890"
APP_CONFIG = {
    "keycloak": {
        "url": "https://log.wien/auth",
        "realm": "logwien",
        "clientId": "wn-smartmeter",
    },
    "b2cApiUrl": "https://portal.example/b2c/1.0",
    "b2bApiUrl": "https://portal.example/b2b/1.0",
    "wnsmApiUrl": "https://portal.example/sm/api",
    "b2cApiKey": "b2c-key",
    "b2bApiKey": "b2b-key",
}
CONTRACTS = [
    {
        "geschaeftspartner": CUSTOMER,
        "zaehlpunkte": [
            {
                "zaehlpunktnummer": ZP,
                "customLabel": "HauptzÃ¤hler",
                "isActive": True,
                "anlage": {"typ": "TAGSTROM"},
                "idexStatus": {"granularity": {"status": "QUARTER_HOUR"}},
            }
        ],
    },
    {
        "geschaeftspartner": "other",
        "zaehlpunkte": [{"zaehlpunktnummer": ZP, "isActive": False}],
    },
    {
        "geschaeftspartner": CUSTOMER,
        "zaehlpunkte": [{"zaehlpunktnummer": OTHER, "isActive": False}],
    },
]


class Response:
    """Small response double for the requests calls of the clients."""

    def __init__(
        self,
        status_code: int = 200,
        payload=None,
        *,
        text: str = "",
        content=None,
        headers: dict | None = None,
        url: str = "https://example.test",
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self._has_json = payload is not None
        self.text = text
        if content is None:
            content = text
        self.content = content.encode() if isinstance(content, str) else (content or b"")
        self.headers = headers or {}
        self.url = url

    def json(self):
        if not self._has_json:
            raise ValueError("no JSON")
        return self._payload


class Session:
    """Session double recording every request."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.calls: list[tuple[str, str, dict]] = []
        self.headers: dict[str, str] = {}
        self.cookies = SimpleNamespace(clear=lambda: None)

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs))
        if url == api_const.API_CONFIG_URL:
            return Response(200, payload=APP_CONFIG)
        return self.handler(method, url, kwargs)

    def get(self, url: str, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self.request("POST", url, **kwargs)


def _portal(handler=None, **settings) -> WienerNetzeClient:
    client = WienerNetzeClient("me@example.at", "very-secret-pw", **settings)
    client._config = dict(APP_CONFIG)
    client._config_monotonic = time.monotonic()
    client._apply_config(client._config)
    client.session = Session(handler or (lambda *args: Response(500)))
    return client


def _ready(**settings) -> WienerNetzeClient:
    """Return a portal client with a valid token and cached contracts."""
    client = _portal(**settings)
    client._access_token = "portal-token"
    client._access_token_exp = time.monotonic() + 1000
    client._contracts_cache = CONTRACTS
    client._contracts_day = TODAY
    return client


def _quarter_points(day: date, value: float = 100.0, count: int = 96):
    start = local_midnight(day)
    return [
        (start + timedelta(minutes=15 * index), value, "VALID")
        for index in range(count)
    ]


@pytest.fixture(autouse=True)
def _fixed_now():
    with (
        patch.object(module, "_today", return_value=TODAY),
        patch.object(module, "_now", return_value=NOW),
    ):
        yield


# --------------------------------------------------------------------- login

ACTION_USER = (
    "https://log.wien/auth/realms/logwien/login-actions/authenticate"
    "?session_code=abc&execution=1"
)
ACTION_PASSWORD = (
    "https://log.wien/auth/realms/logwien/login-actions/authenticate"
    "?session_code=abc&execution=2"
)


def _username_page() -> str:
    return (
        "<html><body><form action='" + ACTION_USER.replace("&", "&amp;") + "' method='post'>"
        "<input type='hidden' name='session_code' value='abc'>"
        "<input type='hidden' name='execution' value='1'>"
        "<input type='text' name='username'>"
        "<button type='submit' name='login'>Sign in</button></form></body></html>"
    )


def _password_page(error: bool = False) -> str:
    feedback = (
        "<div class='kc-feedback-text'>Invalid username or password.</div>"
        if error
        else ""
    )
    return (
        f"<html><body>{feedback}<form action='{ACTION_PASSWORD.replace('&', '&amp;')}' method='post'>"
        "<input type='hidden' name='execution' value='2'>"
        "<input type='text' name='username'>"
        "<input type='password' name='password'></form></body></html>"
    )


def _login_handler(*, wrong_password: bool = False):
    calls = {"token": []}

    def handler(method: str, url: str, kwargs: dict):
        if method == "GET" and "/protocol/openid-connect/auth?" in url:
            return Response(200, content=_username_page(), url=url)
        if method == "POST" and url == ACTION_USER:
            assert kwargs["data"]["session_code"] == "abc"
            assert kwargs["data"]["username"] == "me@example.at"
            return Response(200, content=_password_page(wrong_password), url=url)
        if method == "POST" and url == ACTION_PASSWORD:
            assert kwargs["data"]["password"] == "very-secret-pw"
            if wrong_password:
                return Response(200, content=_password_page(True), url=url)
            return Response(
                302,
                headers={
                    "Location": (
                        "https://smartmeter-web.wienernetze.at/#state=xyz"
                        "&code=the%3Dcode&session_state=abc"
                    )
                },
            )
        if method == "POST" and url.endswith("/protocol/openid-connect/token"):
            calls["token"].append(dict(kwargs["data"]))
            return Response(
                200,
                payload={
                    "access_token": "portal-token",
                    "expires_in": 300,
                    "refresh_token": "refresh-token",
                    "refresh_expires_in": 1800,
                    "token_type": "Bearer",
                },
            )
        raise AssertionError(f"unexpected {method} {url}")

    return handler, calls


def test_portal_login_pkce_form_and_token_exchange() -> None:
    """The portal login sends PKCE, parses both Keycloak forms and the code with '='."""
    client = _portal()
    handler, calls = _login_handler()
    client.session = Session(handler)

    client.login()

    assert client.is_logged_in()
    login_url = next(url for method, url, _ in client.session.calls if "/auth?" in url)
    query = parse.parse_qs(parse.urlparse(login_url).query)
    verifier = calls["token"][0]["code_verifier"]
    assert query["code_challenge"][0] == client.generate_code_challenge(verifier)
    assert query["code_challenge_method"][0] == "S256"
    assert query["state"][0] == query["nonce"][0]
    assert calls["token"][0]["grant_type"] == "authorization_code"
    assert calls["token"][0]["code"] == "the=code"
    assert calls["token"][0]["redirect_uri"] == api_const.REDIRECT_URI
    assert client._refresh_token == "refresh-token"


def test_portal_login_shows_error_and_does_not_log_secrets(caplog) -> None:
    """A Keycloak error page raises a login error and never logs the password."""
    client = _portal()
    handler, _calls = _login_handler(wrong_password=True)
    client.session = Session(handler)
    with caplog.at_level(logging.DEBUG), pytest.raises(SmartmeterLoginError):
        client.login()
    assert "very-secret-pw" not in caplog.text
    assert "me@example.at" not in caplog.text


def test_portal_login_fragment_error_raises() -> None:
    client = _portal()
    client.session = Session(lambda method, url, kwargs: Response(200, content=_password_page(), url=ACTION_USER))
    client.session.handler = lambda method, url, kwargs: (
        Response(200, content=_username_page(), url=url)
        if method == "GET"
        else Response(200, content=_password_page(), url=url)
        if url == ACTION_USER
        else Response(
            302,
            headers={"Location": "https://smartmeter-web.wienernetze.at/#error=access_denied"},
        )
    )
    with pytest.raises(SmartmeterLoginError):
        client.login()


def test_portal_refresh_token_is_used_without_full_login() -> None:
    client = _portal()
    client._refresh_token = "old-refresh"
    client._refresh_exp = time.monotonic() + 1000
    calls = []

    def handler(method, url, kwargs):
        assert method == "POST" and url.endswith("/token")
        calls.append(dict(kwargs["data"]))
        return Response(200, payload={"access_token": "new-token", "expires_in": 300})

    client.session = Session(handler)
    client.login()
    assert client._access_token == "new-token"
    assert client._refresh_token == "old-refresh"
    assert calls == [
        {
            "grant_type": "refresh_token",
            "client_id": "wn-smartmeter",
            "refresh_token": "old-refresh",
        }
    ]


# ---------------------------------------------------------------------- http

def test_call_api_keeps_version_path_and_uses_runtime_config() -> None:
    client = WienerNetzeClient("me@example.at", "pw")
    seen = []

    def handler(method: str, url: str, kwargs: dict):
        if url.endswith("/zaehlpunkte"):
            seen.append((url, dict(kwargs.get("headers") or {})))
            return Response(200, payload=CONTRACTS)
        raise AssertionError((method, url))

    client.session = Session(handler)
    client._access_token = "token"
    client._access_token_exp = time.monotonic() + 1000
    client._call_api("zaehlpunkte")

    assert seen[0][0] == "https://portal.example/b2c/1.0/zaehlpunkte"
    assert seen[0][1]["X-Gateway-APIKey"] == "b2c-key"
    assert seen[0][1]["Authorization"] == "Bearer token"


@pytest.mark.parametrize(
    ("status", "headers", "expected", "retry_after"),
    [
        (429, {"Retry-After": "120"}, SmartmeterRateLimitError, 120.0),
        (404, {}, SmartmeterNotFoundError, None),
        (400, {}, SmartmeterQueryError, None),
        (500, {}, SmartmeterConnectionError, None),
        (403, {}, SmartmeterLoginError, None),
    ],
)
def test_call_api_maps_http_status(status, headers, expected, retry_after) -> None:
    client = _ready()
    client.session = Session(
        lambda method, url, kwargs: Response(status, headers=headers, text="error")
    )
    with pytest.raises(expected) as raised:
        client._call_api("zaehlpunkte")
    if retry_after is not None:
        assert raised.value.retry_after == retry_after


def test_call_api_retries_once_after_login_and_refresh() -> None:
    client = _ready()
    calls = []

    def handler(method: str, url: str, kwargs: dict):
        calls.append((method, url, kwargs))
        if url.endswith("/zaehlpunkte") and len(calls) == 1:
            return Response(401)
        if url.endswith("/protocol/openid-connect/token"):
            return Response(200, payload={"access_token": "new-token", "expires_in": 300})
        if url.endswith("/zaehlpunkte"):
            return Response(200, payload=CONTRACTS)
        raise AssertionError(url)

    client.session = Session(handler)
    client._refresh_token = "refresh"
    client._refresh_exp = time.monotonic() + 1000
    payload = client._call_api("zaehlpunkte")
    assert payload == CONTRACTS
    assert any(call[1].endswith("/protocol/openid-connect/token") for call in calls)
    assert sum(1 for call in calls if call[1].endswith("/zaehlpunkte")) == 2


def test_retry_after_accepts_an_http_date() -> None:
    moment = datetime(2026, 12, 30, 9, 5, tzinfo=UTC)
    headers = {"Retry-After": moment.strftime("%a, %d %b %Y %H:%M:%S GMT")}
    with patch.object(module, "_now", return_value=datetime(2026, 12, 30, 9, 0, tzinfo=UTC)):
        assert module._retry_after(headers) == 300.0


# ------------------------------------------------------------ contracts/info

def test_contracts_are_cached_normalised_and_use_active_duplicate() -> None:
    client = _ready(metering_points=None)
    # Reverse the order: the inactive duplicate comes first and must be replaced.
    client._contracts_cache = [
        CONTRACTS[1],
        CONTRACTS[0],
        CONTRACTS[2],
    ]
    client.session = Session(lambda method, url, kwargs: AssertionError(url))

    assert client.metering_points_to_read() == [ZP]
    contracts = client.zaehlpunkte()
    assert contracts[0]["geschaeftspartner"] == CUSTOMER
    assert [item["zaehlpunktnummer"] for item in contracts[0]["zaehlpunkte"]] == [ZP]
    info = contracts[0]["zaehlpunkte"][0]
    assert info["zaehlpunktName"] == "HauptzÃ¤hler"
    assert info["zaehlpunktAnlagentyp"] == "TAGSTROM"
    assert info["device_model"] == "Wiener Netze smart meter (QUARTER_HOUR)"
    described = client.describe_metering_points()
    assert set(described) == {ZP, OTHER}
    assert described[ZP]["zaehlpunktName"] == "HauptzÃ¤hler"


def test_zaehlpunkte_requests_once_and_filters_selection() -> None:
    client = _ready(metering_points=OTHER)
    calls = []

    def handler(method, url, kwargs):
        calls.append(url)
        return Response(200, payload=CONTRACTS)

    client._contracts_cache = None
    client._contracts_day = None
    client.session = Session(handler)
    contracts = client.zaehlpunkte()
    assert calls == ["https://portal.example/b2c/1.0/zaehlpunkte"]
    assert [item["zaehlpunktnummer"] for item in contracts[0]["zaehlpunkte"]] == [OTHER]
    # A later call reuses the day's cache.
    client.session.handler = lambda *args: (_ for _ in ()).throw(AssertionError("requested again"))
    client.zaehlpunkte()
    assert len(calls) == 1


def test_meter_readings_validate_the_returned_metering_point() -> None:
    client = _ready()
    client.session = Session(
        lambda method, url, kwargs: Response(
            200, payload={"zaehlpunkt": OTHER, "zaehlwerke": []}
        )
    )
    with pytest.raises(SmartmeterQueryError):
        client._meter_readings(CUSTOMER, ZP, TODAY - timedelta(days=4), TODAY)


# ------------------------------------------------------------------ readings

def test_historical_data_returns_cumulative_and_quarter_hour_readings() -> None:
    client = _ready()
    cumulative = {
        "obisCode": "1-1:1.8.0",
        "einheit": "WH",
        "messwerte": [{"zeitVon": "2026-12-29T23:00:00Z", "messwert": 13786.353}],
        "data_until": "2026-12-29T23:00:00+00:00",
    }
    yesterday = TODAY - timedelta(days=1)
    client._meter_readings = MagicMock(return_value=[cumulative])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002", "V001"}, "eeg_active": False}
    )
    called_roles = []

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        called_roles.append(role)
        return _quarter_points(yesterday) if role == "V002" else []

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP)

    assert called_roles == ["V002"]
    assert readings[0] == cumulative
    interval = next(reading for reading in readings if reading.get("statistic_id"))
    assert interval["statistic_id"] == f"asm:{ZP.lower()}_consumption"
    assert interval["obisCode"] == "1-1:1.9.0"
    assert interval["wertetyp"] == "QUARTER_HOUR"
    assert len(interval["intervals"]) == 96
    assert interval["history_start"] == "2025-12-30"
    assert "settles_at" not in interval


def test_shadowed_cumulative_obis_is_dropped_in_favour_of_built_reading() -> None:
    client = _ready()
    cumulative_same_obis = {
        "obisCode": "1-1:1.9.0",
        "einheit": "WH",
        "messwerte": [{"zeitVon": "2026-12-29T23:00:00Z", "messwert": 100}],
    }
    cumulative_total = {
        "obisCode": "1-1:1.8.0",
        "einheit": "WH",
        "messwerte": [{"zeitVon": "2026-12-29T23:00:00Z", "messwert": 5000}],
    }
    client._meter_readings = MagicMock(return_value=[cumulative_same_obis, cumulative_total])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002"}, "eeg_active": False}
    )
    client._bewegungsdaten = lambda *args, **kwargs: _quarter_points(
        TODAY - timedelta(days=1), count=4
    )
    readings = client.historical_data(ZP)
    by_obis = {reading.get("obisCode"): reading for reading in readings}
    assert "1-1:1.8.0" in by_obis
    assert by_obis["1-1:1.9.0"].get("statistic_id") == f"asm:{ZP.lower()}_consumption"
    assert sum(
        1 for reading in readings if reading.get("obisCode") == "1-1:1.9.0"
    ) == 1


def test_historical_data_falls_back_to_daily_without_statistic() -> None:
    client = _ready()
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002", "V001"}, "eeg_active": False}
    )
    yesterday = TODAY - timedelta(days=1)
    called_roles = []

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        called_roles.append(role)
        if role == "V001":
            return [(local_midnight(yesterday), 1200.0, "VALID")]
        return []

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP)

    assert called_roles == ["V002", "V001"]
    assert len(readings) == 1
    daily = readings[0]
    assert daily["wertetyp"] == "DAY"
    assert daily["obisCode"] == "1-1:1.9.0"
    assert "statistic_id" not in daily
    assert "intervals" not in daily
    assert daily["messwerte"][0]["messwert"] == 1200.0


def test_historical_data_uses_known_daily_role_only() -> None:
    client = _ready()
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V001"}, "eeg_active": False}
    )
    yesterday = TODAY - timedelta(days=1)
    called_roles = []

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        called_roles.append(role)
        return [(local_midnight(yesterday), 100.0, "VALID")]

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP)
    assert called_roles == ["V001"]
    assert readings[0]["wertetyp"] == "DAY"


def test_history_read_skips_cumulative_and_is_not_cached() -> None:
    client = _ready()
    client._meter_readings = MagicMock(side_effect=AssertionError("cumulative read"))
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002"}, "eeg_active": False}
    )
    first, last = date(2026, 11, 1), date(2026, 11, 30)
    cache_flags = []

    def bewegungsdaten(customer, zp, role, dfrom, duntil, *, cache):
        cache_flags.append(cache)
        return _quarter_points(dfrom, count=4)

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP, first, last)
    assert client._meter_readings.call_count == 0
    assert cache_flags == [False]
    assert readings[0]["statistic_id"].endswith("_consumption")


def test_missing_yesterday_schedules_settles_at_noon() -> None:
    client = _ready()
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002"}, "eeg_active": False}
    )
    client._bewegungsdaten = lambda *args, **kwargs: _quarter_points(
        TODAY - timedelta(days=2)
    )
    readings = client.historical_data(ZP)
    interval = next(reading for reading in readings if reading.get("statistic_id"))
    assert interval["settles_at"] == module._publication_close(TODAY).isoformat()


def test_bewegungsdaten_request_falls_back_and_uses_utc_bounds() -> None:
    client = _ready()
    calls = []

    def call_api(endpoint, base_url=None, query=None, extra_headers=None, **kwargs):
        calls.append((endpoint, base_url, dict(query or {})))
        if base_url.startswith(client._wnsm_url):
            raise SmartmeterNotFoundError("not here")
        return {
            "descriptor": {"einheit": "kWh"},
            "values": [
                {
                    "zeitpunktVon": "2026-12-29T23:00:00.000Z",
                    "wert": 0.5,
                    "geschaetzt": False,
                }
            ],
        }

    client._call_api = call_api
    points = client._bewegungsdaten(
        CUSTOMER, ZP, "V002", date(2026, 12, 29), date(2026, 12, 30), cache=False
    )
    assert [(call[1], call[2]["rolle"]) for call in calls] == [
        ("https://portal.example/sm/api", "V002"),
        ("https://portal.example/b2c/1.0", "V002"),
    ]
    assert calls[0][0] == module.BEWEGUNGSDATEN_ENDPOINT
    assert calls[0][2]["geschaeftspartner"] == CUSTOMER
    assert calls[0][2]["zaehlpunktnummer"] == ZP
    assert calls[0][2]["zeitpunktVon"] == "2026-12-28T23:00:00.000Z"
    assert calls[0][2]["zeitpunktBis"] == "2026-12-30T22:59:59.999Z"
    assert calls[0][2]["aggregat"] == "NONE"
    assert calls[0][2]["wandler"] == "false"
    assert points == [(datetime(2026, 12, 29, 23, 0, tzinfo=UTC), 500.0, "VALID")]


def test_bewegungsdaten_parse_units_estimates_nulls_and_duplicates() -> None:
    payload = {
        "descriptor": {"einheit": "kWh"},
        "values": [
            {"zeitpunktVon": "2026-12-29T23:00:00.000Z", "wert": 0.5, "geschaetzt": False},
            {"zeitpunktVon": "2026-12-29T23:00:00.000Z", "wert": 0.7, "geschaetzt": True},
            {"zeitpunktVon": "2026-12-29T23:15:00.000Z", "wert": None},
            {"zeitpunktVon": "2026-12-29T23:30:00.000Z", "wert": "bad"},
        ],
    }
    points, error = module._series_points(payload, daily=False)
    assert error is None
    assert len(points) == 1
    start, wh, status = points[0]
    assert wh == 700.0 and status == "ESTIMATED"

    wh_payload = {
        "descriptor": {"einheit": "Wh"},
        "values": [{"zeitpunktVon": "2026-12-29T23:00:00Z", "wert": 500}],
    }
    points, _ = module._series_points(wh_payload, daily=False)
    assert points[0][1] == 500.0

    unknown = {
        "descriptor": {"einheit": "furlong"},
        "values": [{"zeitpunktVon": "2026-12-29T23:00:00Z", "wert": 5}],
    }
    points, error = module._series_points(unknown, daily=False)
    assert points == [] and "unknown unit" in error


def test_bewegungsdaten_cache_waits_for_noon_then_rechecks() -> None:
    client = _ready()
    points = _quarter_points(TODAY - timedelta(days=2), count=4)
    calls = []
    client._bewegungsdaten_request = lambda *args: (
        calls.append(args)
        or {
            "descriptor": {"einheit": "Wh"},
            "values": [
                {
                    "zeitpunktVon": "2026-12-27T23:00:00.000Z",
                    "wert": 100,
                }
            ],
        }
    )
    first = date(2026, 12, 30)
    result = client._bewegungsdaten_chunk(
        CUSTOMER, ZP, "V002", first, first, cache=True, daily=False
    )
    assert len(result) == 1 and len(calls) == 1
    # Before noon the cached empty/old answer is reused.
    client._bewegungsdaten_chunk(
        CUSTOMER, ZP, "V002", first, first, cache=True, daily=False
    )
    assert len(calls) == 1
    afternoon = datetime(2026, 12, 30, 13, 0, tzinfo=VIENNA)
    with patch.object(module, "_now", return_value=afternoon):
        client._bewegungsdaten_chunk(
            CUSTOMER, ZP, "V002", first, first, cache=True, daily=False
        )
    assert len(calls) == 2


# ----------------------------------------------------------------------- EEG

def test_active_energy_community_adds_grid_and_community_statistics() -> None:
    client = _ready()
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002", "G001"}, "eeg_active": True}
    )
    yesterday = TODAY - timedelta(days=1)
    total = _quarter_points(yesterday, value=100.0, count=4)
    total[-1] = (total[-1][0], 50.0, "VALID")
    grid = _quarter_points(yesterday, value=70.0, count=4)
    roles = []

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        roles.append(role)
        return total if role == "V002" else grid if role == "G001" else []

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP)

    assert roles == ["V002", "G001"]
    by_id = {reading["statistic_id"]: reading for reading in readings if "statistic_id" in reading}
    assert set(by_id) == {
        f"asm:{ZP.lower()}_consumption",
        f"asm:{ZP.lower()}_grid",
        f"asm:{ZP.lower()}_eeg",
    }
    assert "obisCode" in by_id[f"asm:{ZP.lower()}_consumption"]
    assert "obisCode" not in by_id[f"asm:{ZP.lower()}_grid"]
    assert "obisCode" not in by_id[f"asm:{ZP.lower()}_eeg"]
    grid_wh = [item["wh"] for item in by_id[f"asm:{ZP.lower()}_grid"]["intervals"]]
    eeg_wh = [item["wh"] for item in by_id[f"asm:{ZP.lower()}_eeg"]["intervals"]]
    assert grid_wh == [70.0] * 4
    # 100 - 70 = 30; 50 - 70 is clamped to 0.
    assert eeg_wh == [30.0, 30.0, 30.0, 0.0]


def test_feed_in_energy_community_uses_u001_and_production_statistics() -> None:
    client = _ready()
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"E002", "U001"}, "eeg_active": True}
    )
    yesterday = TODAY - timedelta(days=1)
    total = _quarter_points(yesterday, value=80.0, count=2)
    grid = _quarter_points(yesterday, value=30.0, count=2)
    roles = []

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        roles.append(role)
        return total if role == "E002" else grid if role == "U001" else []

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP)
    assert roles == ["E002", "U001"]
    interval = next(
        reading for reading in readings if reading.get("statistic_id", "").endswith("_production")
    )
    assert interval["obisCode"] == "1-1:2.9.0"
    by_id = {reading["statistic_id"]: reading for reading in readings if "statistic_id" in reading}
    assert f"asm:{ZP.lower()}_production_grid" in by_id
    assert f"asm:{ZP.lower()}_production_eeg" in by_id
    assert [item["wh"] for item in by_id[f"asm:{ZP.lower()}_production_eeg"]["intervals"]] == [50.0, 50.0]


def test_energy_community_grid_failure_is_non_fatal() -> None:
    client = _ready()
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002", "G001"}, "eeg_active": True}
    )
    yesterday = TODAY - timedelta(days=1)

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        if role == "G001":
            raise SmartmeterQueryError("no grid role")
        return _quarter_points(yesterday, count=4)

    client._bewegungsdaten = bewegungsdaten
    readings = client.historical_data(ZP)
    assert [reading["statistic_id"] for reading in readings] == [
        f"asm:{ZP.lower()}_consumption"
    ]


def test_profile_meta_detects_roles_and_active_participation() -> None:
    payload = {
        "zaehlwerke": [{"profileRole": "V002"}, {"profileRole": "G001"}],
        "eagTeilnahmen": [
            {"status": "A", "dateFrom": "2026-01-01", "dateTo": "2026-12-31"},
        ],
    }
    meta = module._profile_meta(payload, TODAY)
    assert meta["roles"] == {"V002", "G001"}
    assert meta["eeg_active"] is True

    ended = {
        "zaehlwerke": [{"profileRole": "V002"}],
        "eagTeilnahmen": [{"status": "A", "dateFrom": "2025-01-01", "dateTo": "2025-12-31"}],
    }
    assert module._profile_meta(ended, TODAY)["eeg_active"] is False


# ------------------------------------------------------------ consumptions

def test_consumptions_are_parsed_attached_and_cached() -> None:
    client = _ready(metering_points=ZP)
    calls = []

    def call_api(endpoint, **kwargs):
        calls.append(endpoint)
        return {
            "consumptionYesterday": None,
            "consumptionDayBeforeYesterday": {
                "value": 13864,
                "validated": True,
                "date": "2026-12-29T23:00:00.000Z",
            },
        }

    client._call_api = call_api
    first = client.consumptions()
    second = client.consumptions()
    assert calls == ["zaehlpunkt/consumptions"]
    assert first == second
    assert first[0]["zaehlpunktnummer"] == ZP
    assert first[0]["consumptionYesterday"] is None
    assert first[0]["consumptionDayBeforeYesterday"]["value"] == 13864


# ------------------------------------------------------------------- factory

def test_factory_builds_portal_and_official_clients_with_options() -> None:
    portal = get_client(
        "wiener_netze",
        {
            "username": "me",
            "password": "pw",
            "metering_points": ZP,
            "reread_days": 7,
            "history": "month",
        },
    )
    assert isinstance(portal, WienerNetzeClient)
    assert portal.metering_points == (ZP,)
    assert portal.reread_days == 7
    assert portal.history == "month"

    official = get_client(
        "wiener_netze",
        {
            "auth_mode": "official",
            "client_id": "client-id",
            "client_secret": "client-secret",
            "api_key": "api-key",
            "metering_points": ZP,
            "reread_days": 5,
            "history": "maximum",
        },
    )
    assert isinstance(official, WienerNetzeOfficialClient)
    assert official.client_id == "client-id"
    assert official.client_secret == "client-secret"
    assert official.api_key == "api-key"
    assert official.metering_points == (ZP,)
    assert official.reread_days == 5
    assert official.history == "maximum"


# ------------------------------------------------------------------- official

def _official(handler=None, **settings) -> WienerNetzeOfficialClient:
    client = WienerNetzeOfficialClient("client-id", "client-secret", "api-key", **settings)
    client._config = dict(APP_CONFIG)
    client._config_monotonic = time.monotonic()
    client._auth_base, _client_id = module._keycloak_base(client._config)
    client.session = Session(handler or (lambda *args: Response(500)))
    return client


def test_official_login_and_points_request() -> None:
    client = _official()
    calls = []

    def handler(method: str, url: str, kwargs: dict):
        calls.append((method, url, kwargs))
        if method == "POST" and url.endswith("/token"):
            assert kwargs["data"] == {
                "grant_type": "client_credentials",
                "client_id": "client-id",
                "client_secret": "client-secret",
            }
            return Response(200, payload={"access_token": "official-token", "expires_in": 300})
        if method == "GET" and url.endswith("/zaehlpunkte"):
            assert kwargs["headers"]["x-Gateway-APIKey"] == "api-key"
            assert kwargs["headers"]["Authorization"] == "Bearer official-token"
            return Response(
                200,
                payload={"$rootArray": [{"zaehlpunktnummer": ZP, "zaehlpunktname": "Haus"}]},
            )
        raise AssertionError(url)

    client.session = Session(handler)
    client.login()
    contracts = client.zaehlpunkte()
    assert contracts == [
        {
            "zaehlpunkte": [
                {
                    "zaehlpunktnummer": ZP,
                    "zaehlpunktname": "Haus",
                    "zaehlpunktName": "Haus",
                    "device_model": "Wiener Netze smart meter (official API)",
                }
            ]
        }
    ]
    assert client.is_logged_in()


def test_official_historical_data_reads_cumulative_quarter_and_validates_point() -> None:
    client = _official()
    client._token = "token"
    client._token_exp = time.monotonic() + 1000
    client._points = {ZP: {"zaehlpunktnummer": ZP, "zaehlpunktName": "Haus"}}
    client._points_day = TODAY
    requested = []

    def api_request(path: str, params=None, *, retry=True):
        requested.append((path, dict(params or {})))
        typ = (params or {}).get("wertetyp")
        if typ == "METER_READ":
            return {
                "zaehlpunkt": ZP,
                "zaehlwerke": [
                    {
                        "obisCode": "1-1:1.8.0",
                        "einheit": "kWh",
                        "messwerte": [
                            {
                                "zeitVon": "2026-12-29T23:00:00Z",
                                "zeitBis": "2026-12-30T00:00:00Z",
                                "messwert": 13.786,
                            }
                        ],
                    }
                ],
            }
        if typ == "QUARTER_HOUR":
            return {
                "zaehlpunkt": ZP,
                "zaehlwerke": [
                    {
                        "obisCode": "1-1:1.9.0",
                        "einheit": "Wh",
                        "messwerte": [
                            {
                                "zeitVon": "2026-12-29T23:00:00Z",
                                "zeitBis": "2026-12-29T23:15:00Z",
                                "messwert": 250,
                                "qualitaet": "VALID",
                            }
                        ],
                    }
                ],
            }
        raise AssertionError(typ)

    client._api_request = api_request
    readings = client.historical_data(ZP)
    cumulative = next(reading for reading in readings if reading["obisCode"] == "1-1:1.8.0")
    assert cumulative["einheit"] == "Wh"
    assert cumulative["messwerte"][0]["messwert"] == 13786.0
    interval = next(reading for reading in readings if "statistic_id" in reading)
    assert interval["statistic_id"] == f"asm:{ZP.lower()}_consumption"
    assert interval["intervals"][0]["wh"] == 250.0
    assert {params["wertetyp"] for _path, params in requested} == {"METER_READ", "QUARTER_HOUR"}
    assert all(params["datumVon"] <= params["datumBis"] for _path, params in requested)

    client._api_request = lambda *args, **kwargs: {
        "zaehlpunkt": OTHER,
        "zaehlwerke": [],
    }
    with pytest.raises(SmartmeterQueryError):
        client._official_messwerte(ZP, "QUARTER_HOUR", TODAY, TODAY)


def test_official_daily_fallback_and_wrong_returned_point() -> None:
    client = _official()
    client._token = "token"
    client._token_exp = time.monotonic() + 1000
    client._points = {ZP: {"zaehlpunktnummer": ZP}}
    client._points_day = TODAY

    def api_request(path: str, params=None, *, retry=True):
        typ = (params or {}).get("wertetyp")
        if typ == "METER_READ":
            return {"zaehlpunkt": ZP, "zaehlwerke": []}
        if typ == "QUARTER_HOUR":
            return {"zaehlpunkt": ZP, "zaehlwerke": []}
        if typ == "DAY":
            return {
                "zaehlpunkt": ZP,
                "zaehlwerke": [
                    {
                        "obisCode": "1-1:1.9.0",
                        "einheit": "kWh",
                        "messwerte": [
                            {
                                "zeitVon": "2026-12-28T23:00:00Z",
                                "zeitBis": "2026-12-29T23:00:00Z",
                                "messwert": 5.0,
                            }
                        ],
                    }
                ],
            }
        raise AssertionError(typ)

    client._api_request = api_request
    readings = client.historical_data(ZP)
    assert len(readings) == 1
    assert readings[0]["wertetyp"] == "DAY"
    assert readings[0]["messwerte"][0]["messwert"] == 5000.0
    assert "statistic_id" not in readings[0]

    client._api_request = lambda *args, **kwargs: {
        "zaehlpunkt": OTHER,
        "zaehlwerke": [],
    }
    with pytest.raises(SmartmeterQueryError):
        client._official_messwerte(ZP, "QUARTER_HOUR", TODAY, TODAY)
