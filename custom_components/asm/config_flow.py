"""Config flow for the Austria Smartmeter integration.

The steps every provider goes through are here: choosing the provider, the
credentials and their check, and the options. What differs between providers is
in their modules in ``flows`` (see flows/base.py), and the steps a provider adds
come in with its mixins.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback

from .api.errors import SmartmeterError, SmartmeterLoginError
from .const import (
    CONF_ENVIEW_HOST,
    CONF_PORTAL_HOST,
    CONF_PROVIDER,
    DOMAIN,
    LOGGER,
    PROVIDERS,
    PROVIDER_WIENER_NETZE,
)
from .flows import CONFIG_FLOW_MIXINS, OPTIONS_FLOW_MIXINS, provider_flow


class AustriaSmartMeterConfigFlow(*CONFIG_FLOW_MIXINS, ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Austria Smartmeter."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        super().__init__()
        self._provider: str = PROVIDER_WIENER_NETZE
        self._reauth_entry: ConfigEntry | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step (provider selection)."""
        if user_input is not None:
            self._provider = user_input[CONF_PROVIDER]
            # Kept in the flow context so the choice survives a restart while
            # the flow is waiting for the credentials.
            self.context[CONF_PROVIDER] = self._provider
            return await self.async_step_credentials()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_PROVIDER, default=PROVIDER_WIENER_NETZE
                    ): vol.In(PROVIDERS)
                }
            ),
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start re-authentication for an existing config entry."""
        entry_id = self.context.get("entry_id")
        entry = (
            self.hass.config_entries.async_get_entry(entry_id)
            if entry_id
            else None
        )
        if entry is None:
            return self.async_abort(reason="reauth_failed")
        self._reauth_entry = entry
        self._provider = entry_data.get(CONF_PROVIDER, PROVIDER_WIENER_NETZE)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for new credentials and update the existing entry."""
        entry = self._reauth_entry
        if entry is None:
            return self.async_abort(reason="reauth_failed")
        flow = provider_flow(entry.data.get(CONF_PROVIDER, self._provider))
        effective = {**entry.data, **entry.options}
        if user_input is None:
            return self.async_show_form(
                step_id="reauth_confirm",
                data_schema=flow.reauth_schema(effective),
                description_placeholders={"provider_name": flow.name},
            )

        errors: dict[str, str] = {}
        try:
            data = flow.reauth_data(entry.data, user_input)
            await flow.async_reauth_check(self.hass, flow.client({**data, **entry.options}))
        except SmartmeterLoginError as err:
            LOGGER.warning("Re-authentication failed for %s: %s", flow.provider, err)
            errors["base"] = "invalid_auth"
        except SmartmeterError as err:
            LOGGER.warning("Could not reach %s during re-authentication: %s", flow.provider, err)
            errors["base"] = flow.connection_error
        except Exception:  # noqa: BLE001
            LOGGER.exception("Unexpected error during re-authentication")
            errors["base"] = "unknown"
        else:
            updated_options = dict(entry.options)
            # A portal address stored in options would otherwise shadow the
            # address just entered in the re-authentication form.
            for key in (CONF_PORTAL_HOST, CONF_ENVIEW_HOST):
                if key in data and key in updated_options:
                    updated_options.pop(key)
            self.hass.config_entries.async_update_entry(entry, data=data)
            if updated_options != dict(entry.options):
                self.hass.config_entries.async_update_entry(entry, options=updated_options)
            if entry.state is ConfigEntryState.LOADED:
                await self.hass.config_entries.async_reload(entry.entry_id)
            return self.async_abort(reason="reauth_successful")

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=flow.reauth_schema(effective),
            errors=errors,
            description_placeholders={"provider_name": flow.name},
        )

    async def async_step_credentials(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the credentials step.

        The provider decides what it asks for (a portal login, an API key, a port
        or a market area), what the entry stores and is unique by, how the
        credentials are checked and what follows a successful check.
        """
        flow = provider_flow(self.context.get(CONF_PROVIDER) or self._provider)
        if user_input is None:
            return flow.credentials_form(self)

        if (result := await flow.async_submit_credentials(self, user_input)) is not None:
            return result

        identifier, entry_data = flow.entry_data(user_input)
        await self.async_set_unique_id(flow.unique_id(identifier))
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        try:
            checked = await flow.async_check(self.hass, flow.client(entry_data))
        except SmartmeterLoginError as err:
            LOGGER.warning("Config flow: login failed for %s: %s", flow.provider, err)
            errors["base"] = "invalid_auth"
        except SmartmeterError as err:
            LOGGER.warning("Config flow: could not query %s: %s", flow.provider, err)
            errors["base"] = flow.connection_error
        except Exception:  # noqa: BLE001
            LOGGER.exception("Config flow: unexpected error during login")
            errors["base"] = "unknown"
        else:
            # Never put a credential into the entry title.
            title = f"{flow.name} ({flow.entry_label(identifier)})"
            return await flow.async_checked(self, title, entry_data, checked)

        return flow.credentials_form(self, errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return AustriaSmartMeterOptionsFlow()


class AustriaSmartMeterOptionsFlow(*OPTIONS_FLOW_MIXINS, OptionsFlow):
    """Handle the options flow; the provider decides what it offers."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        provider = self.config_entry.data.get(CONF_PROVIDER, PROVIDER_WIENER_NETZE)
        return await provider_flow(provider).async_options(self, user_input)
