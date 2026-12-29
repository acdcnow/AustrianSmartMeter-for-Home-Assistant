"""Shared options of the regional portal providers.

These providers read a configurable window again on every poll and import a
configurable history depth. Accounts with more than one metering point can
also choose which of them are read; the checkboxes come from the client's
cached discovery, so opening the options sends no portal request.
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from ..api.reading_builders import (
    DEFAULT_HISTORY,
    DEFAULT_REREAD_DAYS,
    HISTORY_CHOICES,
    MAX_REREAD_DAYS,
    MIN_REREAD_DAYS,
    limit_reread_days,
    normalise_metering_points,
)
from ..const import CONF_HISTORY, CONF_METERING_POINTS, CONF_REREAD_DAYS
from ..interval import scan_interval_field
from .base import ProviderFlow


def _point_label(identifier: str, info: Any) -> str:
    name = str((info or {}).get("zaehlpunktName") or "").strip() if isinstance(info, dict) else ""
    return identifier if not name or name == identifier else f"{identifier} · {name}"


class RegionalFlow(ProviderFlow):
    """Provider flow with history, re-read and metering-point options."""

    default_reread_days = DEFAULT_REREAD_DAYS
    supports_metering_points = True
    host_field: str | None = None

    def normalise_host(self, value: Any) -> str:
        return str(value or "").strip()

    def _metering_points_field(self, entry: Any, current: dict[str, Any]) -> dict[Any, Any]:
        client = getattr(getattr(entry, "runtime_data", None), "client", None)
        describe = getattr(client, "describe_metering_points", None)
        described = describe() if callable(describe) else {}
        if not isinstance(described, dict):
            described = {}
        chosen = normalise_metering_points(current.get(CONF_METERING_POINTS))
        if described:
            keys = [str(key) for key in described if str(key)]
            chosen_keys = [
                key
                for key in keys
                if any(item.upper() == key.upper() for item in chosen)
            ]
            default = chosen_keys or keys
            return {
                vol.Optional(CONF_METERING_POINTS, default=default): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(
                                value=key,
                                label=_point_label(key, described.get(key)),
                            )
                            for key in keys
                        ],
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                )
            }
        return {
            vol.Optional(
                CONF_METERING_POINTS, default=", ".join(chosen)
            ): str
        }

    def _options_schema(self, entry: Any, current: dict[str, Any]) -> dict[Any, Any]:
        fields: dict[Any, Any] = {}
        if self.host_field:
            fields[
                vol.Required(
                    self.host_field, default=str(current.get(self.host_field) or "")
                )
            ] = str
        if self.supports_metering_points:
            fields.update(self._metering_points_field(entry, current))
        fields[
            vol.Required(
                CONF_REREAD_DAYS,
                default=limit_reread_days(
                    current.get(CONF_REREAD_DAYS), self.default_reread_days
                ),
            )
        ] = vol.All(
            NumberSelector(
                NumberSelectorConfig(
                    min=MIN_REREAD_DAYS,
                    max=MAX_REREAD_DAYS,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                )
            ),
            vol.Coerce(int),
        )
        fields[
            vol.Required(
                CONF_HISTORY,
                default=current.get(CONF_HISTORY) or DEFAULT_HISTORY,
            )
        ] = SelectSelector(
            SelectSelectorConfig(
                options=list(HISTORY_CHOICES),
                translation_key=CONF_HISTORY,
                mode=SelectSelectorMode.LIST,
            )
        )
        fields.update(scan_interval_field(entry))
        return fields

    async def async_options(
        self, flow: Any, user_input: dict[str, Any] | None
    ) -> Any:
        entry = flow.config_entry
        current = {**entry.data, **entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            host_value: str | None = None
            if self.host_field:
                try:
                    host_value = self.normalise_host(user_input.get(self.host_field))
                except ValueError:
                    errors[self.host_field] = "invalid_host"
            if not errors:
                data = dict(user_input)
                if self.host_field and host_value is not None:
                    data[self.host_field] = host_value
                if self.supports_metering_points and CONF_METERING_POINTS in data:
                    data[CONF_METERING_POINTS] = ", ".join(
                        normalise_metering_points(data.get(CONF_METERING_POINTS))
                    )
                data[CONF_REREAD_DAYS] = limit_reread_days(
                    data.get(CONF_REREAD_DAYS), self.default_reread_days
                )
                history = data.get(CONF_HISTORY) or DEFAULT_HISTORY
                data[CONF_HISTORY] = (
                    history if history in HISTORY_CHOICES else DEFAULT_HISTORY
                )
                return flow.async_create_entry(data=data)
            current = {**current, **user_input}
        return flow.async_show_form(
            step_id="init",
            data_schema=vol.Schema(self._options_schema(entry, current)),
            errors=errors,
        )
