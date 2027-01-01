"""Coordinator and recorder integration for the Wiener Netze readings."""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.asm import statistics
from custom_components.asm.api import client_wn as module
from custom_components.asm.api.client_wn import WienerNetzeClient
from custom_components.asm.api.reading_builders import VIENNA, local_midnight
from custom_components.asm.const import DOMAIN
from custom_components.asm.coordinator import AustriaSmartMeterCoordinator

TODAY = date(2026, 12, 30)
NOW = datetime(2026, 12, 30, 13, 0, tzinfo=VIENNA)
ZP = "AT0010000000000000001000015145436"
CUSTOMER = "1234567890"
CONTRACTS = [
    {
        "geschaeftspartner": CUSTOMER,
        "zaehlpunkte": [{"zaehlpunktnummer": ZP, "customLabel": "Hauptzähler", "isActive": True}],
    }
]
STATISTIC = f"asm:{ZP.lower()}_consumption"
GRID = f"asm:{ZP.lower()}_grid"
EEG = f"asm:{ZP.lower()}_eeg"


@pytest.fixture
async def mock_recorder_before_hass(async_setup_recorder_instance) -> None:
    """Set up the recorder before Home Assistant, for recorder_mock."""


def _points(day: date, value: float, status: str = "VALID"):
    start = local_midnight(day)
    return [
        (start + timedelta(minutes=15 * index), value, status)
        for index in range(96)
    ]


def _wiener_netze_client() -> WienerNetzeClient:
    client = WienerNetzeClient("me", "pw", history="none", reread_days=2)
    client._access_token = "token"
    client._access_token_exp = time.monotonic() + 1000
    client._contracts_cache = CONTRACTS
    client._contracts_day = TODAY
    client._meter_readings = MagicMock(return_value=[])
    client._profiles_for = MagicMock(
        return_value={"roles": {"V002", "G001"}, "eeg_active": True}
    )
    client.consumptions = MagicMock(return_value=[])
    two_days = [TODAY - timedelta(days=2), TODAY - timedelta(days=1)]

    def bewegungsdaten(customer, zp, role, first, last, *, cache):
        if role == "V002":
            return [point for day in two_days for point in _points(day, 100.0)]
        if role == "G001":
            return [point for day in two_days for point in _points(day, 70.0)]
        return []

    client._bewegungsdaten = bewegungsdaten
    return client


async def test_coordinator_imports_wiener_netze_quarter_hour_and_eeg_statistics(
    recorder_mock: Recorder, hass: HomeAssistant
) -> None:
    client = _wiener_netze_client()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "provider": "wiener_netze",
            "username": "me",
            "password": "pw",
            "history": "none",
            "reread_days": 2,
        },
        unique_id="wiener_netze_me",
    )
    entry.add_to_hass(hass)

    with (
        patch.object(module, "_today", return_value=TODAY),
        patch.object(module, "_now", return_value=NOW),
        patch("custom_components.asm.coordinator.get_client", return_value=client),
    ):
        coordinator = AustriaSmartMeterCoordinator(hass, entry)
        data = await coordinator._async_update_data()
        assert len(data[ZP]["readings"]) == 3
        imported = list(statistics.statistic_readings(data))
        assert {reading["statistic_id"] for _zp, reading in imported} == {
            STATISTIC,
            GRID,
            EEG,
        }
        with patch.object(statistics, "_today", return_value=TODAY):
            await coordinator._statistics.async_import(data)
    await async_wait_recording_done(hass)

    rows = await hass.async_add_executor_job(
        statistics_during_period,
        hass,
        local_midnight(TODAY - timedelta(days=2)),
        None,
        {STATISTIC, GRID, EEG},
        "hour",
        None,
        {"state", "sum"},
    )
    assert len(rows[STATISTIC]) == 48
    assert len(rows[GRID]) == 48
    assert len(rows[EEG]) == 48
    assert rows[STATISTIC][0]["state"] == pytest.approx(0.4)
    assert rows[STATISTIC][-1]["sum"] == pytest.approx(19.2)
    assert rows[GRID][0]["state"] == pytest.approx(0.28)
    assert rows[GRID][-1]["sum"] == pytest.approx(13.44)
    assert rows[EEG][0]["state"] == pytest.approx(0.12)
    assert rows[EEG][-1]["sum"] == pytest.approx(5.76)
