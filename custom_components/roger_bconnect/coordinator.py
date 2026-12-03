"""Data update coordinator for Roger BConnect."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field, replace

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    DeviceInfo,
    GateCommand,
    GateStatus,
    IOState,
    LogEvent,
    MovePlan,
    RogerAuthError,
    RogerBConnectClient,
    RogerError,
    new_events,
    plan_move,
)
from .const import (
    AUTH_FAILURES_BEFORE_REAUTH,
    DEVICE_INFO_REFRESH,
    DOMAIN,
    EVENT_TYPE,
    EVENT_TYPE_ROUTINE,
    EVENTS_REFRESH,
    MOVE_POLL_SECONDS,
    MOVE_START_GRACE_SECONDS,
    MOVE_TIMEOUT_SECONDS,
    SCAN_INTERVAL_IDLE,
    SCAN_INTERVAL_MOVING,
    SIGNAL_PASSAGE,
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
    """Polls gate status (faster while moving), drives to positions, fires log events."""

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
        self._last_event_seq: int | None = None
        self._move_task: asyncio.Task | None = None
        self._auth_failures = 0

    @property
    def has_admin(self) -> bool:
        return self.client.has_pin

    # ------------------------------------------------------------------ polling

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
                self._fire_new_events(self._events)
            data.events = self._events
            self._auth_failures = 0
        except RogerAuthError as err:
            # A sleeping control unit can also refuse a login: ask for the PIN only
            # after repeated rejections.
            self._auth_failures += 1
            _LOGGER.debug("Admin login failed (%s×): %s", self._auth_failures, err)
            if self._auth_failures == AUTH_FAILURES_BEFORE_REAUTH:
                _LOGGER.warning("PIN rejected by the module, starting re-authentication")
                self.config_entry.async_start_reauth(self.hass)
        except RogerError as err:
            _LOGGER.debug("Admin data unavailable: %s", err)

    # ------------------------------------------------------------------ log events

    def _fire_new_events(self, events: list[LogEvent]) -> None:
        fresh, self._last_event_seq = new_events(events, self._last_event_seq)
        if not fresh:
            return
        base = {
            "config_entry_id": self.config_entry.entry_id,
            "device_id": self._device_id(),
            "entity_id": self._cover_entity_id(),
            "name": self.config_entry.title,
        }
        for ev in fresh:
            event_type = EVENT_TYPE_ROUTINE if ev.is_routine else EVENT_TYPE
            self.hass.bus.async_fire(event_type, {**base, **ev.as_dict()})

        # No timestamps in the log: all photocell activations of one read = one passage.
        activations = sum(ev.is_photocell for ev in fresh)
        if activations:
            async_dispatcher_send(
                self.hass, SIGNAL_PASSAGE.format(self.config_entry.entry_id), activations
            )

    def _device_id(self) -> str | None:
        registry = dr.async_get(self.hass)
        identifier = (DOMAIN, self.config_entry.unique_id)
        if hasattr(registry, "async_get_device_by_identifier"):  # HA 2026.x+
            device = registry.async_get_device_by_identifier(
                identifier, self.config_entry.entry_id
            )
        else:
            device = registry.async_get_device(identifiers={identifier})
        return device.id if device else None

    def _cover_entity_id(self) -> str | None:
        return er.async_get(self.hass).async_get_entity_id(
            "cover", DOMAIN, f"{self.config_entry.unique_id}_gate"
        )

    # ------------------------------------------------------------------ commands

    async def async_send_command(self, command: GateCommand, *, cancel_move: bool = True) -> None:
        if cancel_move:
            await self.async_cancel_move()
        try:
            await self.client.send_command(command)
        except RogerError as err:
            raise HomeAssistantError(f"Gate command {command.name} failed: {err}") from err
        # Gate reacts within ~0.6 s; poll fast until it settles.
        self.update_interval = SCAN_INTERVAL_MOVING
        self._events_updated = None  # pick up the new log entry soon
        await self.async_request_refresh()

    # ------------------------------------------------------------------ position drive

    async def async_cancel_move(self) -> None:
        task, self._move_task = self._move_task, None
        if task and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def async_set_position(self, percent_open: int) -> None:
        """Drive to a position: OPEN/CLOSE, then STOP when the target step is reached.

        Fully open/closed targets run to the limit switch (no STOP).
        """
        await self.async_cancel_move()
        try:
            status = await self.client.get_gate_status()
            plan = plan_move(status, percent_open)
        except RogerError as err:
            raise HomeAssistantError(f"Cannot move gate: {err}") from err
        if plan is None:
            return
        await self.async_send_command(plan.command, cancel_move=False)
        if plan.stop_at_target:
            self._move_task = self.config_entry.async_create_background_task(
                self.hass, self._run_move(plan), f"{DOMAIN} move to {plan.target_raw}"
            )

    async def _run_move(self, plan: MovePlan) -> None:
        start = time.monotonic()
        try:
            while True:
                await asyncio.sleep(MOVE_POLL_SECONDS)
                elapsed = time.monotonic() - start
                status = await self.client.get_gate_status()
                if self.data is not None:
                    self.async_set_updated_data(replace(self.data, status=status))

                if plan.reached(status.raw_position) and (
                    plan.moving_as_planned(status.action) or elapsed < MOVE_START_GRACE_SECONDS
                ):
                    _LOGGER.debug("Target %s reached (pos %s), STOP", plan.target_raw, status.raw_position)
                    await self.client.send_command(GateCommand.STOP)
                    break
                if elapsed > MOVE_START_GRACE_SECONDS and not plan.moving_as_planned(status.action):
                    # Stopped or reversed by itself (photocell, obstacle, other command): leave it.
                    _LOGGER.info("Gate no longer moving as planned (%s), move aborted", status.action.name)
                    break
                if elapsed > MOVE_TIMEOUT_SECONDS:
                    _LOGGER.warning("Move timeout, sending STOP")
                    await self.client.send_command(GateCommand.STOP)
                    break
        except RogerError as err:
            _LOGGER.error("Move to position failed: %s – sending STOP", err)
            with contextlib.suppress(RogerError):
                await self.client.send_command(GateCommand.STOP)
        finally:
            if self._move_task is asyncio.current_task():
                self._move_task = None
            self._events_updated = None
            await self.async_request_refresh()
