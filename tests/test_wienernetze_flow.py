"""Tests of the Wiener Netze config flow, re-authentication, options and diagnostics."""
from __future__ import annotations

from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.asm.api.client_wn import WienerNetzeClient
from custom_components.asm.api.errors import SmartmeterLoginError
from custom_components.asm.const import DOMAIN
from custom_components.asm.coordinator import AustriaSmartMeterCoordinator
from custom_components.asm.diagnostics import async_get_config_entry_diagnostics

ZP = "AT0010000000000000001000015145436"
OTHER = "AT0010000000000000001000015145437"
CONTRACTS = [{"geschaeftspartner": "123", "zaehlpunkte": [{"zaehlpunktnummer": ZP}]}]


def _defaults(result: dict) -> dict:
    return {
        str(key): (key.default() if callable(key.default) else None)
        for key in result["data_schema"].schema
    }


async def _credentials(hass: HomeAssistant) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["step_id"] == "user"
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"provider": "wiener_netze"}
    )


def _client() -> MagicMock:
    client = MagicMock()
    client.zaehlpunkte.return_value = CONTRACTS
    return client


async def test_portal_setup_has_mode_fields_and_keeps_portal_entry_shape(
    hass: HomeAssistant,
) -> None:
    result = await _credentials(hass)
    assert result["step_id"] == "credentials"
    assert _defaults(result) == {
        "auth_mode": "portal",
        "username": "",
        "password": "",
        "client_id": "",
        "client_secret": "",
        "api_key": "",
    }
    with patch("custom_components.asm.flows.base.get_client", return_value=_client()) as factory, \
            patch("custom_components.asm.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "auth_mode": "portal",
                "username": "Me@Example.at",
                "password": "pw",
                "client_id": "",
                "client_secret": "",
                "api_key": "",
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Wiener Netze (Me@Example.at)"
    assert result["data"] == {
        "provider": "wiener_netze",
        "username": "Me@Example.at",
        "password": "pw",
    }
    assert result["result"].unique_id == "wiener_netze_me@example.at"
    assert factory.call_args.args == ("wiener_netze", result["data"])
    factory.return_value.login.assert_called_once()


async def test_official_setup_stores_oauth_credentials_and_hashes_unique_id(
    hass: HomeAssistant,
) -> None:
    result = await _credentials(hass)
    with patch("custom_components.asm.flows.base.get_client", return_value=_client()) as factory, \
            patch("custom_components.asm.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "auth_mode": "official",
                "client_id": "client-123",
                "client_secret": "secret",
                "api_key": "api-key",
                "username": "",
                "password": "",
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Wiener Netze (Official API: client-123)"
    assert result["data"] == {
        "provider": "wiener_netze",
        "auth_mode": "official",
        "client_id": "client-123",
        "client_secret": "secret",
        "api_key": "api-key",
    }
    expected = f"wiener_netze_official_{sha256('official:client-123'.encode()).hexdigest()[:16]}"
    assert result["result"].unique_id == expected
    assert factory.call_args.args == ("wiener_netze", result["data"])


async def test_setup_rejects_missing_fields_of_the_chosen_mode(hass: HomeAssistant) -> None:
    result = await _credentials(hass)
    form = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "auth_mode": "portal",
            "username": "me",
            "password": "",
            "client_id": "",
            "client_secret": "",
            "api_key": "",
        },
    )
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "credentials"
    assert form["errors"] == {"password": "invalid_input"}

    result = await _credentials(hass)
    form = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "auth_mode": "official",
            "client_id": "client-123",
            "client_secret": "secret",
            "api_key": "",
            "username": "",
            "password": "",
        },
    )
    assert form["type"] is FlowResultType.FORM
    assert form["errors"] == {"api_key": "invalid_input"}


async def test_reauth_updates_portal_password_and_keeps_options(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "wiener_netze", "username": "me", "password": "old"},
        options={"scan_interval": 90, "history": "month", "reread_days": 6},
        unique_id="wiener_netze_me",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data=entry.data,
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert _defaults(result)["auth_mode"] == "portal"
    assert _defaults(result)["username"] == "me"
    client = MagicMock()
    with patch("custom_components.asm.flows.base.get_client", return_value=client):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "auth_mode": "portal",
                "username": "me",
                "password": "new",
                "client_id": "",
                "client_secret": "",
                "api_key": "",
            },
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {
        "provider": "wiener_netze",
        "username": "me",
        "password": "new",
    }
    assert entry.options == {"scan_interval": 90, "history": "month", "reread_days": 6}
    client.login.assert_called_once()


async def test_reauth_official_keeps_an_unchanged_secret(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "provider": "wiener_netze",
            "auth_mode": "official",
            "client_id": "client-123",
            "client_secret": "old-secret",
            "api_key": "old-key",
        },
        unique_id="wiener_netze_official_test",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data=entry.data,
    )
    assert _defaults(result)["auth_mode"] == "official"
    assert _defaults(result)["client_id"] == "client-123"
    with patch("custom_components.asm.flows.base.get_client", return_value=MagicMock()):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "auth_mode": "official",
                "client_id": "client-123",
                "client_secret": "",
                "api_key": "new-key",
                "username": "",
                "password": "",
            },
        )
    assert result["type"] is FlowResultType.ABORT
    assert entry.data == {
        "provider": "wiener_netze",
        "auth_mode": "official",
        "client_id": "client-123",
        "client_secret": "old-secret",
        "api_key": "new-key",
    }


async def test_reauth_shows_the_form_again_on_a_rejected_login(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "wiener_netze", "username": "me", "password": "old"},
        unique_id="wiener_netze_me",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data=entry.data,
    )
    client = MagicMock()
    client.login.side_effect = SmartmeterLoginError("rejected")
    with patch("custom_components.asm.flows.base.get_client", return_value=client):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "auth_mode": "portal",
                "username": "me",
                "password": "wrong",
                "client_id": "",
                "client_secret": "",
                "api_key": "",
            },
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data["password"] == "old"


async def test_options_show_metering_points_settings_and_scan_interval(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "wiener_netze", "username": "me", "password": "pw"},
        unique_id="wiener_netze_me",
    )
    entry.add_to_hass(hass)
    client = MagicMock()
    client.describe_metering_points.return_value = {
        ZP: {"zaehlpunktName": "Hauptzähler"},
        OTHER: {"zaehlpunktName": "Garage"},
    }
    entry.runtime_data = SimpleNamespace(client=client)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    defaults = _defaults(result)
    assert set(defaults["metering_points"]) == {ZP, OTHER}
    assert defaults["reread_days"] == 4
    assert defaults["history"] == "year"
    assert defaults["scan_interval"] == 360
    assert client.describe_metering_points.call_count == 1
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "metering_points": [ZP],
            "reread_days": 6.0,
            "history": "month",
            "scan_interval": 90,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "metering_points": ZP,
        "reread_days": 6,
        "history": "month",
        "scan_interval": 90,
    }


async def test_options_offer_text_without_a_loaded_client(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "wiener_netze", "username": "me", "password": "pw"},
        unique_id="wiener_netze_me",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = {str(key): value for key, value in result["data_schema"].schema.items()}
    assert schema["metering_points"] is str
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "metering_points": f" {ZP}, {OTHER} ",
            "reread_days": 4,
            "history": "year",
            "scan_interval": 360,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["metering_points"] == f"{ZP}, {OTHER}"


async def test_coordinator_passes_options_to_the_wiener_netze_client(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "provider": "wiener_netze",
            "username": "me",
            "password": "pw",
            "metering_points": ZP,
        },
        options={"metering_points": OTHER, "reread_days": 7, "history": "month"},
        unique_id="wiener_netze_me",
    )
    coordinator = AustriaSmartMeterCoordinator(hass, entry)
    assert isinstance(coordinator.client, WienerNetzeClient)
    assert coordinator.client.metering_points == (OTHER,)
    assert coordinator.client.reread_days == 7
    assert coordinator.client.history == "month"
    assert coordinator._statistics._reads_per_import == 4


async def test_diagnostics_redact_oauth_secrets(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "provider": "wiener_netze",
            "auth_mode": "official",
            "client_id": "client-123",
            "client_secret": "very-secret-client",
            "api_key": "very-secret-key",
            "username": "me@example.at",
            "password": "very-secret-password",
        },
        unique_id="wiener_netze_official_test",
    )
    entry.add_to_hass(hass)
    entry.runtime_data = SimpleNamespace(
        provider="wiener_netze", last_update_success=True, data={}
    )
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    serialized = str(diagnostics)
    for secret in (
        "client-123",
        "very-secret-client",
        "very-secret-key",
        "me@example.at",
        "very-secret-password",
    ):
        assert secret not in serialized
    assert diagnostics["entry"]["data"]["client_secret"] == "**REDACTED**"
