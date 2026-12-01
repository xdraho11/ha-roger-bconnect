"""Data update coordinator for Roger BConnect."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    DeviceInfo,
    GateCommand,
    GateStatus,
    IOState,
    LogEvent,
    RogerBConnectClient,
    RogerError,
)
from .const import (
    DEVICE_INFO_REFRESH,
    DOMAIN,
    EVENTS_REFRESH,
    SCAN_INTERVAL_IDLE,
    SCAN_INTERVAL_MOVING,
)

_LOGGER = logging.getLogger(__name__)

type RogerConfigEntry = ConfigEntry[RogerCoordinator]


@dataclass(slots=True)
class RogerData:
    """Control data is always present; admin data only with a PIN (None if unavailable)."""

    status: GateStatus
    info: DeviceInfo
    io: IOState | None = None
    events: list[LogEvent] = field(default_factory=list)
    runtime: dict[str, float | None] | None = None


class RogerCoordinator(DataUpdateCoordinator[RogerData]):
    """Polls gate status; faster while the gate moves."""

    config_entry: RogerConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: RogerConfigEntry,
        client: RogerBConnectClient,
        info: DeviceInfo,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL_IDLE,
        )
        self.client = client
        self._info = info
        self._info_updated = dt_util.utcnow()
        self._events: list[LogEvent] = []
        self._events_updated = None

    @property
    def has_admin(self) -> bool:
        return self.client.has_pin

    async def _async_update_data(self) -> RogerData:
        now = dt_util.utcnow()
        try:
            if now - self._info_updated >= DEVICE_INFO_REFRESH:
                self._info = await self.client.get_device_info()
                self._info_updated = now
            status = await self.client.get_gate_status()
        except RogerError as err:
            self.update_interval = SCAN_INTERVAL_IDLE
            raise UpdateFailed(str(err)) from err

        data = RogerData(status=status, info=self._info)
        if self.has_admin:
            await self._update_admin(data, now)

        self.update_interval = SCAN_INTERVAL_MOVING if status.is_moving else SCAN_INTERVAL_IDLE
        return data

    async def _update_admin(self, data: RogerData, now) -> None:
        """Admin reads must never break gate control: failures only blank admin data."""
        try:
            data.io = await self.client.get_io()
            if data.status.is_moving:
                data.runtime = await self.client.get_runtime()
            if self._events_updated is None or now - self._events_updated >= EVENTS_REFRESH:
                self._events = await self.client.get_events()
                self._events_updated = now
            data.events = self._events
        except RogerError as err:
            _LOGGER.debug("Admin data unavailable: %s", err)

    async def async_send_command(self, command: GateCommand) -> None:
        try:
            await self.client.send_command(command)
        except RogerError as err:
            raise HomeAssistantError(f"Gate command {command.name} failed: {err}") from err
        # Gate reacts within ~0.6 s; poll fast until it settles.
        self.update_interval = SCAN_INTERVAL_MOVING
        self._events_updated = None  # pick up the new log entry soon
        await self.async_request_refresh()
