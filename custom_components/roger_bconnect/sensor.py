"""Sensors for Roger BConnect."""

from __future__ import annotations

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfElectricCurrent
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import GateAction, PowerStatus
from .const import SIGNAL_PASSAGE
from .coordinator import RogerConfigEntry
from .entity import RogerEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: RogerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    c = entry.runtime_data
    entities: list[SensorEntity] = [
        RogerPowerSensor(c, "power"),
        RogerGateStateSensor(c, "gate_state"),
        RogerManeuversSensor(c, "maneuvers"),
    ]
    if c.has_admin:
        entities += [
            RogerLastEventSensor(c, "last_event"),
            RogerLastCommandSensor(c, "last_command"),
            RogerPassagesSensor(c, "passages"),
            RogerRuntimeSensor(c, "motor_current", "AMP"),
            RogerRuntimeSensor(c, "motor_speed", "RPM"),
        ]
    async_add_entities(entities)


class RogerPowerSensor(RogerEntity, SensorEntity):
    _attr_translation_key = "power"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [p.name.lower() for p in PowerStatus]
    _attr_icon = "mdi:power-plug-battery"

    @property
    def native_value(self) -> str | None:
        p = self.coordinator.data.status.power
        return p.name.lower() if p is not None else None


class RogerGateStateSensor(RogerEntity, SensorEntity):
    """Detailed controller state (incl. stopped / unblocked) for automations."""

    _attr_translation_key = "gate_state"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [a.name.lower() for a in GateAction]
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str:
        return self.coordinator.data.status.action.name.lower()

    @property
    def extra_state_attributes(self) -> dict:
        s = self.coordinator.data.status
        return {"raw_action": s.raw_action, "raw_position": s.raw_position}


class RogerManeuversSensor(RogerEntity, SensorEntity):
    """Total number of manoeuvres (``key=001`` cntrs[0])."""

    _attr_translation_key = "maneuvers"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_icon = "mdi:counter"

    @property
    def native_value(self) -> int | None:
        return self.coordinator.data.info.maneuvers


class RogerLastEventSensor(RogerEntity, SensorEntity):
    """Newest entry of the controller event log (needs PIN)."""

    _attr_translation_key = "last_event"
    _attr_icon = "mdi:history"

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.data.events)

    @property
    def native_value(self) -> str | None:
        events = self.coordinator.data.events
        return events[0].text[:255] if events else None

    @property
    def extra_state_attributes(self) -> dict:
        events = self.coordinator.data.events
        if not events:
            return {}
        e = events[0]
        return {
            "sequence": e.seq,
            "source": e.source,
            "gate_status": e.status_text,
            "command_inputs": e.command_inputs,
            "safety_inputs": e.safety_inputs,
            "recent": [f"#{x.seq} {x.text} ({x.status_text})" for x in events[:10]],
        }


class RogerLastCommandSensor(RogerEntity, SensorEntity):
    """Newest command in the log and who sent it (radio, terminal board, BConnect...). Needs PIN."""

    _attr_translation_key = "last_command"
    _attr_icon = "mdi:remote"

    def _last(self):
        return next((e for e in self.coordinator.data.events if e.is_command), None)

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.data.events)

    @property
    def native_value(self) -> str | None:
        e = self._last()
        return e.text[:255] if e else None

    @property
    def extra_state_attributes(self) -> dict:
        e = self._last()
        if e is None:
            return {}
        return {
            "sequence": e.seq,
            "source": e.source,
            "command": e.value_text,
            "gate_status": e.status_text,
        }


class RogerPassagesSensor(RogerEntity, RestoreSensor):
    """Passages through the gate: photocell interrupted, counted once per log read.

    Kept by Home Assistant (restored on restart); the controller has no such counter.
    Needs PIN.
    """

    _attr_translation_key = "passages"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_icon = "mdi:walk"

    def __init__(self, coordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._count = 0

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_sensor_data()
        if last is not None and isinstance(last.native_value, (int, float)):
            self._count = int(last.native_value)
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_PASSAGE.format(self.coordinator.config_entry.entry_id),
                self._handle_passage,
            )
        )

    @callback
    def _handle_passage(self, activations: int) -> None:
        self._count += 1
        self.async_write_ha_state()

    @property
    def native_value(self) -> int:
        return self._count


class RogerRuntimeSensor(RogerEntity, SensorEntity):
    """Motor runtime value (``key=017``); 0 while the gate is idle. Needs PIN."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, key: str, runtime_name: str) -> None:
        super().__init__(coordinator, key)
        self._runtime_name = runtime_name
        self._attr_translation_key = key
        if runtime_name == "AMP":
            self._attr_device_class = SensorDeviceClass.CURRENT
            self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        else:
            self._attr_native_unit_of_measurement = "rpm"
            self._attr_icon = "mdi:speedometer"

    @property
    def native_value(self) -> float | None:
        data = self.coordinator.data
        if not data.status.is_moving:
            return 0
        if data.runtime is None:
            return None
        return data.runtime.get(self._runtime_name)
