"""Coordinator and recorder integration for the regional reading builders."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.asm import statistics
from custom_components.asm.api.base import SmartmeterClient
from custom_components.asm.api.reading_builders import (
    daily_reading,
    interval_reading,
    local_midnight,
)
from custom_components.asm.const import DOMAIN
from custom_components.asm.coordinator import AustriaSmartMeterCoordinator

TODAY = date(2026, 12, 20)
DAY = TODAY - timedelta(days=1)
POINT = "101"
STATISTIC = "asm:101_consumption"


@pytest.fixture
async def mock_recorder_before_hass(async_setup_recorder_instance) -> None:
    """Set up the recorder before Home Assistant, for recorder_mock."""


class _FakeClient(SmartmeterClient):
    """A regional provider returning one interval day and one daily fallback."""

    def __init__(self, readings: list[dict]) -> None:
        super().__init__("me", "pw")
        self.readings = readings

    def login(self):
        return self

    def is_logged_in(self) -> bool:
        return True

    def is_login_expired(self) -> bool:
        return False

    def zaehlpunkte(self) -> list[dict]:
        return [
            {
                "zaehlpunkte": [
                    {
                        "zaehlpunktnummer": POINT,
                        "zaehlpunktName": "Meter",
                        "zaehlpunktAnlagentyp": "Strom",
                    }
                ]
            }
        ]

    def consumptions(self) -> list[dict]:
        return []

    def historical_data(self, zaehlpunktnummer, date_from=None, date_until=None) -> list[dict]:
        return self.readings


def _readings() -> list[dict]:
    start = local_midnight(DAY)
    interval = interval_reading(
        zaehlpunkt=POINT,
        meter_name="Meter",
        points=[
            (start + timedelta(minutes=15 * index), 100.0, "VALID")
            for index in range(96)
        ],
        interval_minutes=15,
        register="consumption",
        obis="1-1:1.9.0",
        name="Energy Consumption Interval",
        label="Consumption",
        history_start=DAY,
    )
    daily = daily_reading(
        zaehlpunkt=POINT,
        meter_name="Meter",
        points=[(start, 9600.0, "VALID")],
        obis="1-1:1.9.0",
        name="Energy Consumption Daily",
        history_start=DAY,
    )
    return [interval, daily]


async def test_coordinator_imports_interval_statistics_and_skips_daily_fallback(
    recorder_mock: Recorder, hass: HomeAssistant
) -> None:
    readings = _readings()
    client = _FakeClient(readings)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "stromnetz_graz", "username": "me", "password": "pw"},
        unique_id="stromnetz_graz_me",
    )
    entry.add_to_hass(hass)

    with patch("custom_components.asm.coordinator.get_client", return_value=client):
        coordinator = AustriaSmartMeterCoordinator(hass, entry)
        data = await coordinator._async_update_data()

    assert len(data[POINT]["readings"]) == 2
    imported = list(statistics.statistic_readings(data))
    assert len(imported) == 1
    assert imported[0][0] == POINT
    assert imported[0][1]["statistic_id"] == STATISTIC
    assert imported[0][1]["wertetyp"] == "QUARTER_HOUR"

    with patch.object(statistics, "_today", return_value=TODAY):
        await coordinator._statistics.async_import(data)
    await async_wait_recording_done(hass)

    rows = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        local_midnight(DAY),
        None,
        {STATISTIC},
        "hour",
        None,
        {"state", "sum"},
    )
    imported_rows = rows.get(STATISTIC, [])
    assert len(imported_rows) == 24
    assert imported_rows[0]["state"] == pytest.approx(0.4)
    assert imported_rows[-1]["sum"] == pytest.approx(9.6)
    assert "asm:101_daily" not in rows
