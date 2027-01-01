"""Issue #20: Salzburg Netz keeps the last published day over a publication gap."""
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.asm import statistics
from custom_components.asm.api import client_salzburgnetz as module
from custom_components.asm.api.client_salzburgnetz import SalzburgNetzClient
from custom_components.asm.const import DOMAIN

OWN = "AT0040000506100000000000010219407"
GPNR = "10655913"
STATISTIC = f"asm:{OWN.lower()}_consumption"
TODAY = date(2026, 12, 29)
VIENNA = module._vienna()


@pytest.fixture
async def mock_recorder_before_hass(async_setup_recorder_instance) -> None:
    """Set up the recorder before Home Assistant, for recorder_mock."""


def _records(days: list[date], value: str = "0,25") -> list[dict]:
    """Return a complete day (96 quarter hours) of load profile rows per day."""
    rows: list[dict] = []
    for day in days:
        start = datetime(day.year, day.month, day.day, tzinfo=VIENNA)
        for quarter in range(96):
            moment = start + timedelta(minutes=15 * quarter)
            rows.append(
                {
                    "Datum": day.strftime("%d.%m.%Y"),
                    "Uhrzeit": moment.strftime("%H:%M:%S"),
                    "UTC": "+1",
                    "Zählpunktbezeichnung": OWN,
                    "OBIS": "1-1:1.9.0 G.01",
                    "OBIS_Kurzbeschreibung": "Verbrauch gesamt lt. Messung",
                    "Wert": value,
                    "Einheit": "kWh",
                    "Qualität_Beschreibung": "Wert ist gültig(L1)",
                }
            )
    return rows


def _states(hass: HomeAssistant) -> tuple[State, State]:
    """Return the load profile sensor and the Latest Data sensor of the metering point."""
    states = hass.states.async_all("sensor")
    values = [
        state for state in states
        if state.attributes.get("statistic_id") == STATISTIC
        and state.attributes.get("device_class") == "energy"
    ]
    latest = [
        state for state in states
        if state.attributes.get("statistic_id") == STATISTIC
        and state.attributes.get("device_class") == "timestamp"
    ]
    assert len(values) == 1 and len(latest) == 1
    return values[0], latest[0]


async def _rows(hass: HomeAssistant) -> list[dict]:
    """Return the stored hourly rows of the metering point's consumption statistic."""
    await async_wait_recording_done(hass)
    found = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        datetime(2026, 12, 23, tzinfo=UTC),
        None,
        {STATISTIC},
        "hour",
        None,
        {"state", "sum"},
    )
    return found[STATISTIC]


async def test_issue20_timeline_keeps_and_recovers_the_last_published_day(
    recorder_mock: Recorder, hass: HomeAssistant, monkeypatch
) -> None:
    """With the issue's settings the last published day is kept and later days are imported."""
    published: list[date] = [date(2026, 12, 24)]

    def answer(url: str, body: dict):
        if url == module.ANLAGE_URL:
            return {
                "PartnerNr": GPNR,
                "Vertraege": [
                    {"Zählpunkt": OWN, "Sparte": "Strom", "Anlage_ist_aktiv": "X"}
                ],
            }
        if url == module.EQUIPMENT_URL:
            return []
        if url == module.PROFILE_URLS["profile_eg"]:
            return []
        if url == module.PROFILE_URLS["profile"]:
            ab = date.fromisoformat(body["AB"])
            bis = date.fromisoformat(body["BIS"])
            return _records([day for day in published if ab <= day <= bis])
        raise AssertionError(url)

    monkeypatch.setattr(
        SalzburgNetzClient, "_post", lambda self, url, body: answer(url, body)
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Salzburg Netz (10655913)",
        unique_id="salzburgnetz_10655913",
        data={
            "provider": "salzburgnetz",
            "api_key": "key",
            "gpnr": GPNR,
            "metering_points": OWN,
            "reread_days": 3,
            "history": "none",
        },
        options={"scan_interval": 360},
    )
    entry.add_to_hass(hass)

    now = datetime(2026, 12, 29, 13, 0, tzinfo=VIENNA)
    with (
        patch.object(module, "_today", return_value=TODAY),
        patch.object(module, "_api_today", return_value=TODAY),
        patch.object(module, "_now", return_value=now),
        patch.object(statistics, "_today", return_value=TODAY),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.state is ConfigEntryState.LOADED
    value_state, latest_state = _states(hass)
    assert float(value_state.state) == 250.0
    assert value_state.attributes["data_until"] == "2026-12-24T23:00:00+00:00"
    assert value_state.attributes["history_start"] == "2026-12-24"
    assert dt_util.parse_datetime(latest_state.state) == datetime(
        2026, 12, 24, 23, 0, tzinfo=UTC
    )
    rows = await _rows(hass)
    assert len(rows) == 24
    assert rows[0]["state"] == pytest.approx(1.0)
    assert rows[-1]["sum"] == pytest.approx(24.0)

    published[:] = [date(2026, 12, 24) + timedelta(days=offset) for offset in range(6)]
    next_day = date(2026, 12, 30)
    with (
        patch.object(module, "_today", return_value=next_day),
        patch.object(module, "_api_today", return_value=next_day),
        patch.object(module, "_now", return_value=datetime(2026, 12, 30, 13, 0, tzinfo=VIENNA)),
        patch.object(statistics, "_today", return_value=next_day),
    ):
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    value_state, latest_state = _states(hass)
    assert float(value_state.state) == 250.0
    assert value_state.attributes["data_until"] == "2026-12-29T23:00:00+00:00"
    assert dt_util.parse_datetime(latest_state.state) == datetime(
        2026, 12, 29, 23, 0, tzinfo=UTC
    )
    rows = await _rows(hass)
    assert len(rows) == 144
    assert rows[-1]["state"] == pytest.approx(1.0)
    assert rows[-1]["sum"] == pytest.approx(144.0)
