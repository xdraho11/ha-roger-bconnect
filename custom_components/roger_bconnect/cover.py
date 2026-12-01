"""Gate cover for Roger BConnect."""

from __future__ import annotations

from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import GateCommand
from .coordinator import RogerConfigEntry
from .entity import RogerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: RogerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([RogerGateCover(entry.runtime_data, "gate")])


class RogerGateCover(RogerEntity, CoverEntity):
    _attr_name = None
    _attr_device_class = CoverDeviceClass.GATE
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    @property
    def _status(self):
        return self.coordinator.data.status

    @property
    def current_cover_position(self) -> int | None:
        return self._status.position

    @property
    def is_closed(self) -> bool | None:
        return self._status.is_closed

    @property
    def is_opening(self) -> bool:
        return self._status.is_opening

    @property
    def is_closing(self) -> bool:
        return self._status.is_closing

    async def async_open_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_send_command(GateCommand.OPEN)

    async def async_close_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_send_command(GateCommand.CLOSE)

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self.coordinator.async_send_command(GateCommand.STOP)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        """Device has no go-to-position command: OPEN/CLOSE + STOP at the target step
        (precision 1/15 of travel). 0 % / 100 % run to the limit switch."""
        await self.coordinator.async_set_position(kwargs[ATTR_POSITION])
