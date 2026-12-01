"""Config flow for Roger BConnect."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST

from .api import RogerAuthError, RogerBConnectClient, RogerError
from .const import CONF_PIN, DOMAIN

SCHEMA = vol.Schema(
    {vol.Required(CONF_HOST): str, vol.Optional(CONF_PIN): str}
)


class RogerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            pin = (user_input.get(CONF_PIN) or "").strip() or None
            client = RogerBConnectClient(host, pin=pin)
            try:
                info = await client.get_device_info()
                if pin:
                    await client.login()
            except RogerAuthError:
                errors["base"] = "invalid_auth"
            except RogerError:
                errors["base"] = "cannot_connect"
            else:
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
