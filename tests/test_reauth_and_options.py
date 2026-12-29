"""Tests of re-authentication and the regional provider options."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.asm.api.errors import SmartmeterLoginError
from custom_components.asm.const import DOMAIN


def _defaults(result: dict) -> dict:
    return {
        str(key): (key.default() if callable(key.default) else None)
        for key in result["data_schema"].schema
    }


async def test_reauth_updates_credentials_and_keeps_options(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "provider": "mein_portal",
            "portal_host": "https://kindberg-davidvo.mein-portal.at",
            "username": "old",
            "password": "old-pw",
        },
        options={"scan_interval": 90, "history": "month", "reread_days": 6},
        unique_id="mein_portal_kindberg-davidvo.mein-portal.at_old",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_REAUTH, "entry_id": entry.entry_id},
        data=entry.data,
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    client = MagicMock()
    with patch("custom_components.asm.flows.base.get_client", return_value=client) as factory:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "portal_host": "kindberg-davidvo.mein-portal.at/kundenportal",
                "username": "new",
                "password": "new-pw",
            },
        )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {
        "provider": "mein_portal",
        "portal_host": "https://kindberg-davidvo.mein-portal.at",
        "username": "new",
        "password": "new-pw",
    }
    assert entry.options == {"scan_interval": 90, "history": "month", "reread_days": 6}
    factory.return_value.login.assert_called_once()


async def test_reauth_shows_the_form_again_on_a_rejected_login(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "stromnetz_graz", "username": "me", "password": "old"},
        unique_id="stromnetz_graz_me",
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
            result["flow_id"], {"username": "me", "password": "wrong"}
        )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data["password"] == "old"


async def test_regional_options_change_history_reread_and_selection(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "stromnetz_graz", "username": "me", "password": "pw", "scan_interval": 60},
        unique_id="stromnetz_graz_me",
    )
    entry.add_to_hass(hass)
    client = MagicMock()
    client.describe_metering_points.return_value = {
        "101": {"zaehlpunktName": "Wohnung"},
        "102": {"zaehlpunktName": "Garage"},
    }
    entry.runtime_data = SimpleNamespace(client=client)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    defaults = _defaults(result)
    assert defaults["reread_days"] == 4
    assert defaults["history"] == "year"
    assert defaults["scan_interval"] == 60
    assert set(defaults["metering_points"]) == {"101", "102"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "metering_points": ["101"],
            "reread_days": 6,
            "history": "month",
            "scan_interval": 90,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        "metering_points": "101",
        "reread_days": 6,
        "history": "month",
        "scan_interval": 90,
    }


async def test_mein_portal_options_edit_and_validate_the_host(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            "provider": "mein_portal",
            "portal_host": "https://kindberg-davidvo.mein-portal.at",
            "username": "me",
            "password": "pw",
        },
        unique_id="mein_portal_kindberg-davidvo.mein-portal.at_me",
    )
    entry.add_to_hass(hass)
    client = MagicMock()
    client.describe_metering_points.return_value = {}
    entry.runtime_data = SimpleNamespace(client=client)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert _defaults(result)["portal_host"] == "https://kindberg-davidvo.mein-portal.at"

    form = {
        "portal_host": "https://example.com",
        "metering_points": "",
        "reread_days": 4,
        "history": "year",
        "scan_interval": 60,
    }
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"portal_host": "invalid_host"}

    form["portal_host"] = "ebnerstrom.mein-portal.at/kundenportal"
    result = await hass.config_entries.options.async_configure(result["flow_id"], form)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["portal_host"] == "https://ebnerstrom.mein-portal.at"


async def test_linz_options_have_no_metering_point_selection(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"provider": "linz_netz", "username": "me", "password": "pw", "scan_interval": 60},
        unique_id="linz_netz_me",
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    defaults = _defaults(result)
    assert "metering_points" not in defaults
    assert defaults["reread_days"] == 7
    assert defaults["history"] == "year"
