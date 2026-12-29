"""Setup of small grid operators using a white-label mein-portal.at portal."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.const import CONF_PASSWORD, CONF_USERNAME

from ..api.client_goesting import normalise_portal_host
from ..const import CONF_PORTAL_HOST, PROVIDER_MEIN_PORTAL
from .regional import RegionalFlow


class MeinPortalFlow(RegionalFlow):
    """A mein-portal.at portal is selected by its address, then asks for the login."""

    provider = PROVIDER_MEIN_PORTAL
    host_field = CONF_PORTAL_HOST

    def normalise_host(self, value: Any) -> str:
        return normalise_portal_host(value)

    def credentials_schema(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_PORTAL_HOST): str,
                vol.Required(CONF_USERNAME): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )

    async def async_submit_credentials(
        self, flow: Any, user_input: dict[str, Any]
    ) -> Any:
        try:
            normalise_portal_host(user_input.get(CONF_PORTAL_HOST))
        except ValueError:
            return self.credentials_form(flow, {CONF_PORTAL_HOST: "invalid_host"})
        return None

    def entry_data(self, user_input: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        host = normalise_portal_host(user_input.get(CONF_PORTAL_HOST))
        username = str(user_input.get(CONF_USERNAME) or "").strip()
        hostname = urlsplit(host).hostname or host
        data = {
            CONF_PORTAL_HOST: host,
            CONF_USERNAME: username,
            CONF_PASSWORD: user_input.get(CONF_PASSWORD) or "",
        }
        return f"{hostname}_{username}", {"provider": self.provider, **data}

    def entry_label(self, identifier: str) -> str:
        return identifier

    def reauth_schema(self, existing: Mapping[str, Any]) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(
                    CONF_PORTAL_HOST,
                    default=str(existing.get(CONF_PORTAL_HOST) or ""),
                ): str,
                vol.Required(
                    CONF_USERNAME, default=str(existing.get(CONF_USERNAME) or "")
                ): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
