"""Base entity for Roger BConnect."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import RogerCoordinator


class RogerEntity(CoordinatorEntity[RogerCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: RogerCoordinator, key: str) -> None:
        super().__init__(coordinator)
        info = coordinator.data.info
        serial = coordinator.config_entry.unique_id
        self._attr_unique_id = f"{serial}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, serial)},
            manufacturer=MANUFACTURER,
            model=f"B74/BConnect + {info.model}" if info.model else "B74/BConnect",
            serial_number=info.serial,
            sw_version=info.module_fw,
            hw_version=f"CU {info.control_unit_fw}" if info.control_unit_fw else None,
            configuration_url=f"http://{coordinator.client.host}/management.html",
        )
