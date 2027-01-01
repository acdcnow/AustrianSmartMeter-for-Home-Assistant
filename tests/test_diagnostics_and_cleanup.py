"""Tests for diagnostics PII redaction and client cleanup on shutdown."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.asm.api.base import SmartmeterClient
from custom_components.asm.const import (
    CONF_API_KEY,
    CONF_GPNR,
    CONF_POSTCODE,
    CONF_PROVIDER,
    CONF_USERNAME,
    DOMAIN,
    PROVIDER_SALZBURGNETZ,
)
from custom_components.asm.coordinator import AustriaSmartMeterCoordinator
from custom_components.asm.diagnostics import async_get_config_entry_diagnostics


class _DummySessionClient(SmartmeterClient):
    """Minimal SmartmeterClient subclass holding a mock session."""

    def __init__(self) -> None:
        super().__init__(username="user", password="pw")
        self.session = MagicMock()

    def login(self) -> None:
        pass

    def is_logged_in(self) -> bool:
        return True

    def is_login_expired(self) -> bool:
        return False

    def zaehlpunkte(self) -> list[dict]:
        return []

    def consumptions(self) -> list[dict]:
        return []

    def historical_data(self, zaehlpunktnummer: str, date_from=None, date_until=None) -> list[dict]:
        return []


async def test_diagnostics_redact_pii_and_preserve_errors(hass: HomeAssistant) -> None:
    """Diagnostics redact GPNR, postcode, title identifiers and meter address/customer info."""
    zp = "AT0040000000000000000000000001234"
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Salzburg Netz (10123456)",
        data={
            CONF_PROVIDER: PROVIDER_SALZBURGNETZ,
            CONF_API_KEY: "secret-api-key",
            CONF_GPNR: "10123456",
            CONF_POSTCODE: "5020",
            CONF_USERNAME: "alice@example.at",
        },
        unique_id="diag_pii_test",
    )
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(
        provider=PROVIDER_SALZBURGNETZ,
        last_update_success=False,
        data={
            zp: {
                "info": {
                    "geschaeftspartner": "10123456",
                    "adresse": {
                        "strasse": "Musterstrasse",
                        "hausnummer": "42",
                        "postleitzahl": "5020",
                        "ort": "Bischofshofen",
                    },
                },
                "readings": [],
                "last_error": "HTTP 429",
            }
        },
    )

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    serialized = str(diagnostics)

    for secret in ("secret-api-key", "10123456", "5020", "alice@example.at", "Musterstrasse", "Bischofshofen"):
        assert secret not in serialized

    assert diagnostics["entry"]["title"] == "Salzburg Netz (**REDACTED**)"
    assert diagnostics["entry"]["data"][CONF_GPNR] == "**REDACTED**"
    assert diagnostics["entry"]["data"][CONF_POSTCODE] == "**REDACTED**"
    assert diagnostics["meters"][zp]["last_error"] == "HTTP 429"


async def test_coordinator_shutdown_closes_client_session(hass: HomeAssistant) -> None:
    """Coordinator shutdown closes the client's underlying HTTP session."""
    client = _DummySessionClient()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PROVIDER: PROVIDER_SALZBURGNETZ, CONF_API_KEY: "k", CONF_GPNR: "10123456"},
        unique_id="shutdown_close_test",
    )
    entry.add_to_hass(hass)

    with patch("custom_components.asm.coordinator.get_client", return_value=client):
        coordinator = AustriaSmartMeterCoordinator(hass, entry)
        await coordinator.async_shutdown()

    client.session.close.assert_called_once()
