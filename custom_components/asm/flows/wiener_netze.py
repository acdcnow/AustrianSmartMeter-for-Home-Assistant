"""Setup and options of Wiener Netze: portal login or official developer API."""
from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from ..api.errors import SmartmeterLoginError
from ..const import (
    AUTH_MODE_CHOICES,
    AUTH_MODE_OFFICIAL,
    AUTH_MODE_PORTAL,
    CONF_API_KEY,
    CONF_AUTH_MODE,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_PASSWORD,
    CONF_PROVIDER,
    CONF_USERNAME,
    PROVIDER_WIENER_NETZE,
)
from .regional import RegionalFlow


def _auth_mode_selector() -> SelectSelector:
    return SelectSelector(
        SelectSelectorConfig(
            options=list(AUTH_MODE_CHOICES),
            translation_key=CONF_AUTH_MODE,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


def _text(value: Any) -> str:
    return str(value or "").strip()


def _normalise_mode(value: Any) -> str:
    mode = _text(value).lower() or AUTH_MODE_PORTAL
    return mode if mode in AUTH_MODE_CHOICES else AUTH_MODE_PORTAL


class WienerNetzeFlow(RegionalFlow):
    """Wiener Netze: portal login or official OAuth2 developer API."""

    provider = PROVIDER_WIENER_NETZE

    def credentials_schema(self) -> vol.Schema:
        """Return the mode selector and all credentials fields.

        Fields of the unselected mode stay empty; ``async_submit_credentials``
        checks only the fields that belong to the chosen mode.
        """
        return vol.Schema(
            {
                vol.Required(CONF_AUTH_MODE, default=AUTH_MODE_PORTAL): _auth_mode_selector(),
                vol.Required(CONF_USERNAME, default=""): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
                vol.Optional(CONF_CLIENT_ID, default=""): str,
                vol.Optional(CONF_CLIENT_SECRET, default=""): str,
                vol.Optional(CONF_API_KEY, default=""): str,
            }
        )

    async def async_submit_credentials(
        self, flow: ConfigFlow, user_input: dict[str, Any]
    ) -> ConfigFlowResult | None:
        """Validate only the credentials that belong to the chosen auth mode."""
        mode = _normalise_mode(user_input.get(CONF_AUTH_MODE))
        errors: dict[str, str] = {}
        if mode == AUTH_MODE_PORTAL:
            if not _text(user_input.get(CONF_USERNAME)):
                errors[CONF_USERNAME] = "invalid_input"
            if not _text(user_input.get(CONF_PASSWORD)):
                errors[CONF_PASSWORD] = "invalid_input"
        else:
            if not _text(user_input.get(CONF_CLIENT_ID)):
                errors[CONF_CLIENT_ID] = "invalid_input"
            if not _text(user_input.get(CONF_CLIENT_SECRET)):
                errors[CONF_CLIENT_SECRET] = "invalid_input"
            if not _text(user_input.get(CONF_API_KEY)):
                errors[CONF_API_KEY] = "invalid_input"
        if errors:
            return self.credentials_form(flow, errors)
        return None

    def entry_data(self, user_input: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
        """Return the identifier and stored data of the chosen auth mode."""
        mode = _normalise_mode(user_input.get(CONF_AUTH_MODE))
        if mode == AUTH_MODE_OFFICIAL:
            client_id = _text(user_input.get(CONF_CLIENT_ID))
            identifier = f"official:{client_id}"
            data = {
                CONF_PROVIDER: self.provider,
                CONF_AUTH_MODE: AUTH_MODE_OFFICIAL,
                CONF_CLIENT_ID: client_id,
                CONF_CLIENT_SECRET: _text(user_input.get(CONF_CLIENT_SECRET)),
                CONF_API_KEY: _text(user_input.get(CONF_API_KEY)),
            }
            return identifier, data
        identifier = _text(user_input.get(CONF_USERNAME))
        return identifier, {
            CONF_PROVIDER: self.provider,
            CONF_USERNAME: identifier,
            CONF_PASSWORD: _text(user_input.get(CONF_PASSWORD)),
        }

    def entry_label(self, identifier: str) -> str:
        """Return a readable label, never a secret."""
        if identifier.startswith("official:"):
            return f"Official API: {identifier.split(':', 1)[1]}"
        return identifier

    def unique_id(self, identifier: str) -> str:
        """Keep the portal unique id stable; hash the official client id."""
        if identifier.startswith("official:"):
            digest = sha256(identifier.encode()).hexdigest()[:16]
            return f"{self.provider}_official_{digest}"
        return f"{self.provider}_{identifier.lower()}"

    def reauth_schema(self, existing: Mapping[str, Any]) -> vol.Schema:
        """Show the mode and prefill non-secret identifiers, never secrets."""
        mode = _normalise_mode(existing.get(CONF_AUTH_MODE))
        return vol.Schema(
            {
                vol.Required(CONF_AUTH_MODE, default=mode): _auth_mode_selector(),
                vol.Optional(
                    CONF_USERNAME, default=_text(existing.get(CONF_USERNAME))
                ): str,
                vol.Optional(CONF_PASSWORD, default=""): str,
                vol.Optional(
                    CONF_CLIENT_ID, default=_text(existing.get(CONF_CLIENT_ID))
                ): str,
                vol.Optional(CONF_CLIENT_SECRET, default=""): str,
                vol.Optional(CONF_API_KEY, default=""): str,
            }
        )

    def reauth_data(
        self, existing: Mapping[str, Any], user_input: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Return the updated entry data, keeping a blank secret if already stored."""
        mode = _normalise_mode(user_input.get(CONF_AUTH_MODE))
        if mode == AUTH_MODE_OFFICIAL:
            client_id = _text(user_input.get(CONF_CLIENT_ID)) or _text(
                existing.get(CONF_CLIENT_ID)
            )
            client_secret = _text(user_input.get(CONF_CLIENT_SECRET)) or _text(
                existing.get(CONF_CLIENT_SECRET)
            )
            api_key = _text(user_input.get(CONF_API_KEY)) or _text(
                existing.get(CONF_API_KEY)
            )
            if not client_id or not client_secret or not api_key:
                raise SmartmeterLoginError(
                    "Wiener Netze official API needs client ID, client secret and API key."
                )
            return {
                CONF_PROVIDER: self.provider,
                CONF_AUTH_MODE: AUTH_MODE_OFFICIAL,
                CONF_CLIENT_ID: client_id,
                CONF_CLIENT_SECRET: client_secret,
                CONF_API_KEY: api_key,
            }
        username = _text(user_input.get(CONF_USERNAME)) or _text(
            existing.get(CONF_USERNAME)
        )
        password = _text(user_input.get(CONF_PASSWORD)) or _text(
            existing.get(CONF_PASSWORD)
        )
        if not username or not password:
            raise SmartmeterLoginError(
                "Wiener Netze needs the e-mail address and password of the smart meter portal."
            )
        return {
            CONF_PROVIDER: self.provider,
            CONF_USERNAME: username,
            CONF_PASSWORD: password,
        }
