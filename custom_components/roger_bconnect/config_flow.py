"""Config flow for Roger BConnect."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST

from .api import DeviceInfo, RogerAuthError, RogerBConnectClient, RogerError
from .const import CONF_PIN, DOMAIN

SCHEMA = vol.Schema(
    {vol.Required(CONF_HOST): str, vol.Optional(CONF_PIN): str}
)
REAUTH_SCHEMA = vol.Schema({vol.Optional(CONF_PIN): str})


def _clean_pin(user_input: Mapping[str, Any]) -> str | None:
    return (user_input.get(CONF_PIN) or "").strip() or None


async def _validate(host: str, pin: str | None) -> tuple[DeviceInfo | None, dict[str, str]]:
    """Connect (and log in when a PIN is given). Returns device info or form errors."""
    client = RogerBConnectClient(host, pin=pin)
    try:
        info = await client.get_device_info()
        if pin:
            await client.login()
    except RogerAuthError:
        return None, {"base": "invalid_auth"}
    except RogerError:
        return None, {"base": "cannot_connect"}
    return info, {}


class RogerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            pin = _clean_pin(user_input)
            info, errors = await _validate(host, pin)
            if info is not None:
                await self.async_set_unique_id(info.serial or host)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                return self.async_create_entry(
                    title=f"Roger {info.model or 'BConnect'}",
                    data={CONF_HOST: host, CONF_PIN: pin},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host and/or PIN of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            pin = _clean_pin(user_input)
            info, errors = await _validate(host, pin)
            if info is not None:
                await self.async_set_unique_id(info.serial or host)
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_HOST: host, CONF_PIN: pin}
                )
        suggested = user_input or {
            CONF_HOST: entry.data[CONF_HOST],
            CONF_PIN: entry.data.get(CONF_PIN) or "",
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Started by the coordinator when the stored PIN is rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = _clean_pin(user_input)  # empty = continue without admin data
            info, errors = await _validate(entry.data[CONF_HOST], pin)
            if info is not None:
                return self.async_update_reload_and_abort(entry, data_updates={CONF_PIN: pin})
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            description_placeholders={"name": entry.title},
            errors=errors,
        )
