"""Diagnostics for Roger BConnect (Settings → Devices → ⋮ → Download diagnostics)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .const import CONF_PIN
from .coordinator import RogerConfigEntry

# Serial, network and contact details must never end up in a shared diagnostics file.
TO_REDACT = {
    CONF_HOST,
    CONF_PIN,
    "serial",
    "unique_id",
    "mac",
    "ip",
    "ssid",
    "email",
    "phone",
    "address",
    "name_contact",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: RogerConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    info = data.info if data else None
    return async_redact_data(
        {
            "entry": {
                "data": dict(entry.data),
                "unique_id": entry.unique_id,
                "has_pin": coordinator.has_admin,
            },
            "device": {
                "model": info.model,
                "serial": info.serial,
                "module_fw": info.module_fw,
                "control_unit_fw": info.control_unit_fw,
                "alarm_state": info.alarm_state,
                "maneuvers": info.maneuvers,
            }
            if info
            else None,
            "status": asdict(data.status) if data else None,
            "io": asdict(data.io) if data and data.io else None,
            "events": [ev.as_dict() for ev in data.events] if data else [],
            "runtime": data.runtime if data else None,
            "last_update_success": coordinator.last_update_success,
            "move_in_progress": coordinator._move_task is not None,
        },
        TO_REDACT,
    )
