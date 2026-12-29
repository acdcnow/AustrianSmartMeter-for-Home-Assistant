"""Tests of the LINZ NETZ Serviceportal client with mocked JSF pages and CSV exports."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from requests.structures import CaseInsensitiveDict

from custom_components.asm.api.client_linznetz import (
    LinzNetzClient,
    is_daily_export,
    parse_daily_values,
    parse_quarter_hours,
)
from custom_components.asm.api.errors import (
    SmartmeterLoginError,
    SmartmeterQueryError,
    SmartmeterConnectionError,
)
from custom_components.asm.api.reading_builders import VIENNA, local_midnight

SSO_ACTION = "https://sso.linznetz.at/realms/ln/login-actions/authenticate?session_code=abc"
LOGIN_PAGE = f'<html><form action="{SSO_ACTION}" method="post"></form></html>'
CONSUMPTION_PAGE = (
    "<html>"
    '<input type="hidden" name="jakarta.faces.ViewState" value="VS1"/>'
    '<input type="radio" name="myForm1:grid_eval:selectedClass" value="ConsumQuarter"/>'
    '<input type="radio" name="myForm1:unit:selectedClass" value="KWH"/>'
    "</html>"
)
DAILY_PAGE = (
    "<html>"
    '<input type="hidden" name="jakarta.faces.ViewState" value="VS1"/>'
    '<input type="radio" name="myForm1:grid_eval:selectedClass" value="ConsumDaily"/>'
    "</html>"
)
SWITCH_PAGE = (
    '<partial-response><changes><update id="x"><![CDATA['
    '<input type="hidden" name="jakarta.faces.ViewState" value="VS2"/>'
    '<input type="radio" name="myForm1:grid_eval:selectedClass" value="ConsumQuarter"/>'
    '<input type="radio" name="myForm1:unit:selectedClass" value="KWH"/>'
    "]]></update></changes></partial-response>"
)
DAILY_SWITCH_PAGE = (
    '<partial-response><changes><update id="x"><![CDATA['
    '<input type="hidden" name="jakarta.faces.ViewState" value="VS2"/>'
    '<input type="radio" name="myForm1:grid_eval:selectedClass" value="ConsumDaily"/>'
    "]]></update></changes></partial-response>"
)
SHOW_PAGE = (
    '<partial-response><changes><update id="x"><![CDATA['
    '<input type="hidden" name="jakarta.faces.ViewState" value="VS3"/>'
    '<a id="myForm1:exportAreaID:csv">CSV</a>'
    "]]></update></changes></partial-response>"
)
NO_DATA_PAGE = (
    '<partial-response><changes><update id="x"><![CDATA['
    '<input type="hidden" name="jakarta.faces.ViewState" value="VS3"/>'
    "Verbrauchswerte können leider nicht angezeigt werden"
    "]]></update></changes></partial-response>"
)


def _response(
    status: int = 200,
    text: str = "",
    *,
    content: bytes | None = None,
    headers: dict | None = None,
) -> MagicMock:
    response = MagicMock(
        status_code=status,
        text=text,
        content=content if content is not None else text.encode("utf-8"),
        headers=CaseInsensitiveDict(headers or {}),
    )
    return response


def _portal_csv(first: datetime, values: list[float]) -> str:
    lines = ["Datum von;Datum bis;Energiemenge in kWh;Ersatzwert"]
    for index, value in enumerate(values):
        start = first + timedelta(minutes=15 * index)
        end = start + timedelta(minutes=15)
        amount = f"{value:.3f}".replace(".", ",")
        lines.append(f"{start:%d.%m.%Y %H:%M};{end:%d.%m.%Y %H:%M};{amount};")
    return "\r\n".join(lines) + "\r\n"


def _daily_csv(rows: list[tuple[date, float]]) -> str:
    lines = ["Datum;Energiemenge in kWh"]
    for day, value in rows:
        lines.append(f"{day:%d.%m.%Y};{str(value).replace('.', ',')}")
    return "\r\n".join(lines) + "\r\n"


def test_quarter_hour_csv_handles_the_repeated_october_hour() -> None:
    header = "Datum von;Datum bis;Energiemenge in kWh;Ersatzwert"
    rows = [
        f"25.10.2026 {hour}:{minute};25.10.2026 00:00;{value};"
        for hour, value in (("01", "0,1"), ("02", "0,2"), ("02", "0,3"), ("03", "0,4"))
        for minute in ("00", "15", "30", "45")
    ]

    parsed = parse_quarter_hours("\n".join([header, *rows]))

    assert len(parsed) == 16
    assert parsed[datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc)] == 0.2
    assert parsed[datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc)] == 0.3


def test_daily_csv_reports_the_dst_day_length() -> None:
    text = _daily_csv([(date(2026, 10, 25), 2.5)])

    assert is_daily_export(text)
    start, kwh, hours = parse_daily_values(text)[0]
    assert start == datetime(2026, 10, 24, 22, 0, tzinfo=timezone.utc)
    assert kwh == 2.5
    assert hours == 25


def test_a_changed_csv_column_is_a_portal_change() -> None:
    with pytest.raises(SmartmeterQueryError, match="portal changed"):
        parse_quarter_hours(
            "Von;Bis;Leistung in kW\n16.09.2026 00:00;16.09.2026 00:15;0,4\n"
        )


def test_login_follows_the_keycloak_form() -> None:
    client = LinzNetzClient("me", "pw")
    client.session.request = MagicMock(
        side_effect=[_response(text=LOGIN_PAGE), _response(text=CONSUMPTION_PAGE)]
    )

    client.login()

    assert client.is_logged_in()
    assert not client.is_login_expired()
    assert client.session.request.call_count == 2
    login_call = client.session.request.call_args_list[1]
    assert login_call.args[0] == "POST"
    assert login_call.args[1] == SSO_ACTION
    assert login_call.kwargs["data"] == {"username": "me", "password": "pw"}


def test_rejected_login_shows_the_login_form_again() -> None:
    client = LinzNetzClient("me", "wrong")
    client.session.request = MagicMock(
        side_effect=[_response(text=LOGIN_PAGE), _response(text=LOGIN_PAGE)]
    )

    with pytest.raises(SmartmeterLoginError, match="rejected"):
        client.login()


def test_historical_data_downloads_quarter_hours_as_csv() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    first = datetime.combine(day, time.min, VIENNA)
    csv_text = _portal_csv(first, [0.1, 0.2, 0.3, 0.4])
    client = LinzNetzClient("me", "pw")
    client._login_time = datetime.now(timezone.utc)
    client.session.request = MagicMock(
        side_effect=[
            _response(text=CONSUMPTION_PAGE),
            _response(text=SWITCH_PAGE),
            _response(text=SHOW_PAGE),
            _response(
                content=csv_text.encode("utf-8"),
                headers={"Content-Disposition": 'attachment; filename="export.csv"'},
            ),
        ]
    )

    readings = client.historical_data(client._identifier, date_from=day, date_until=day)

    assert len(readings) == 1
    reading = readings[0]
    assert reading["statistic_id"].startswith("asm:linznetz_")
    assert reading["statistic_id"].endswith("_consumption")
    assert reading["wertetyp"] == "QUARTER_HOUR"
    assert reading["interval_minutes"] == 15
    assert [item["wh"] for item in reading["intervals"]] == [100.0, 200.0, 300.0, 400.0]
    assert reading["intervals"][0]["start"] == local_midnight(day).isoformat()
    assert reading["data_until"] == (
        local_midnight(day) + timedelta(hours=1)
    ).isoformat()
    assert client.session.request.call_count == 4
    export_call = client.session.request.call_args_list[3]
    assert export_call.kwargs["data"]["myForm1:grid_eval:selectedClass"] == "ConsumQuarter"
    assert export_call.kwargs["data"]["myForm1:unit:selectedClass"] == "KWH"


def test_historical_data_falls_back_to_daily_values() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    client = LinzNetzClient("me", "pw")
    client._login_time = datetime.now(timezone.utc)
    client.session.request = MagicMock(
        side_effect=[
            _response(text=DAILY_PAGE),
            _response(text=DAILY_SWITCH_PAGE),
            _response(text=SHOW_PAGE),
            _response(
                content=_daily_csv([(day, 3.5)]).encode("utf-8"),
                headers={"Content-Disposition": 'attachment; filename="export.csv"'},
            ),
        ]
    )

    readings = client.historical_data(client._identifier, date_from=day, date_until=day)

    assert len(readings) == 1
    assert readings[0]["wertetyp"] == "DAY"
    assert "statistic_id" not in readings[0]
    assert readings[0]["messwerte"][0]["messwert"] == 3500.0


def test_no_values_for_the_period_returns_an_empty_reading_list() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    client = LinzNetzClient("me", "pw")
    client._login_time = datetime.now(timezone.utc)
    client.session.request = MagicMock(
        side_effect=[
            _response(text=CONSUMPTION_PAGE),
            _response(text=SWITCH_PAGE),
            _response(text=NO_DATA_PAGE),
        ]
    )

    assert client.historical_data(client._identifier, date_from=day, date_until=day) == []
    assert client.session.request.call_count == 3


def test_network_errors_are_connection_errors() -> None:
    import requests

    client = LinzNetzClient("me", "pw")
    client.session.request = MagicMock(side_effect=requests.exceptions.ConnectionError("down"))

    with pytest.raises(SmartmeterConnectionError, match="could not be reached"):
        client.login()


def test_a_non_csv_export_is_refused() -> None:
    day = datetime.now(VIENNA).date() - timedelta(days=2)
    client = LinzNetzClient("me", "pw")
    client._login_time = datetime.now(timezone.utc)
    client.session.request = MagicMock(
        side_effect=[
            _response(text=CONSUMPTION_PAGE),
            _response(text=SWITCH_PAGE),
            _response(text=SHOW_PAGE),
            _response(
                text="<html>export</html>",
                headers={"Content-Disposition": "attachment; filename=export.xml"},
            ),
        ]
    )

    with pytest.raises(SmartmeterQueryError, match="did not deliver a CSV"):
        client.historical_data(client._identifier, date_from=day, date_until=day)
