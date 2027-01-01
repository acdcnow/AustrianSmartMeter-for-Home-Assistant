"""Diagnostics support for the Austria Smartmeter integration."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import (
    CONF_API_KEY,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_ENCRYPTION_KEY,
    CONF_GPNR,
    CONF_PASSWORD,
    CONF_POSTCODE,
    CONF_TOKEN,
    CONF_USERNAME,
)

TO_REDACT = {
    CONF_API_KEY,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_ENCRYPTION_KEY,
    CONF_GPNR,
    CONF_PASSWORD,
    CONF_POSTCODE,
    CONF_TOKEN,
    CONF_USERNAME,
    "geschaeftspartner",
    "adresse",
    "address",
    "strasse",
    "hausnummer",
    "stiege",
    "tuer",
    "postleitzahl",
    "ort",
}


def _redact_title(entry: ConfigEntry) -> str:
    """Scrub username or customer number if embedded in the entry title."""
    title = entry.title
    for key in (CONF_USERNAME, CONF_GPNR):
        value = entry.data.get(key)
        if isinstance(value, str) and value:
            title = title.replace(value, REDACTED)
    return title


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data

    return {
        "entry": {
            "title": _redact_title(entry),
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "provider": getattr(coordinator, "provider", None),
        "last_update_success": coordinator.last_update_success,
        "meters": async_redact_data(coordinator.data, TO_REDACT),
    }
