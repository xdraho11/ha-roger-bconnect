"""Binary sensors for Roger BConnect: alarm + safety inputs (inputs need PIN)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import RogerConfigEntry, RogerCoordinator
from .entity import RogerEntity

_LOGGER = logging.getLogger(__name__)

# Input LED in the web UI: 0 green (idle), 1 red (interrupted), 2 yellow. Limit
# switches report 2 while engaged (gate at the end position).
ACTIVE_STATES = frozenset({1})
LIMIT_SWITCH_ACTIVE_STATES = frozenset({1, 2})


@dataclass(frozen=True, kw_only=True)
class SafetyInputDescription(BinarySensorEntityDescription):
    input_name: str
    active_states: frozenset[int] = ACTIVE_STATES


SAFETY_INPUTS = {
    "ST": SafetyInputDescription(key="input_st", translation_key="input_st", input_name="ST",
                                 device_class=BinarySensorDeviceClass.SAFETY),
    # Polled every 5 s, so short interruptions are missed: the passage event/counter
    # (from the controller log) is the reliable source. Disabled by default.
    "FT1": SafetyInputDescription(key="input_ft1", translation_key="input_ft1", input_name="FT1",
                                  device_class=BinarySensorDeviceClass.OCCUPANCY,
                                  entity_registry_enabled_default=False),
    "FT2": SafetyInputDescription(key="input_ft2", translation_key="input_ft2", input_name="FT2",
                                  device_class=BinarySensorDeviceClass.OCCUPANCY,
                                  entity_registry_enabled_default=False),
    "COS1": SafetyInputDescription(key="input_cos1", translation_key="input_cos1", input_name="COS1",
                                   device_class=BinarySensorDeviceClass.SAFETY),
    "COS2": SafetyInputDescription(key="input_cos2", translation_key="input_cos2", input_name="COS2",
                                   device_class=BinarySensorDeviceClass.SAFETY),
    # Release system engaged = gate mechanically unlocked (LOCK: on = unlocked).
    "SB": SafetyInputDescription(key="input_sb", translation_key="input_sb", input_name="SB",
                                 device_class=BinarySensorDeviceClass.LOCK),
    "FA": SafetyInputDescription(key="input_fa", translation_key="input_fa", input_name="FA",
                                 entity_category=EntityCategory.DIAGNOSTIC,
                                 active_states=LIMIT_SWITCH_ACTIVE_STATES),
    "FC": SafetyInputDescription(key="input_fc", translation_key="input_fc", input_name="FC",
                                 entity_category=EntityCategory.DIAGNOSTIC,
                                 active_states=LIMIT_SWITCH_ACTIVE_STATES),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: RogerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [RogerAlarmSensor(coordinator, "alarm")]
    if coordinator.has_admin:
        io = coordinator.data.io
        if io is None:
            _LOGGER.warning("Admin data not available at setup (wrong PIN?); input sensors skipped")
        else:
            for name, inp in io.safety.items():
                desc = SAFETY_INPUTS.get(name)
                # Decide by configuration only: the momentary state (e.g. an engaged
                # limit switch at startup) must not drop the entity.
                if desc and inp.enabled:
                    entities.append(RogerSafetyInputSensor(coordinator, desc))
    async_add_entities(entities)


class RogerAlarmSensor(RogerEntity, BinarySensorEntity):
    """Active alarm. Without PIN: ``alrs`` flag only; with PIN: alarm names from ``009``."""

    _attr_translation_key = "alarm"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        return data.info.alarm_state != 0 or bool(data.io and data.io.alarms)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        attrs = {"alarm_state": data.info.alarm_state}
        if data.io is not None:
            attrs["alarms"] = data.io.alarms
        return attrs


class RogerSafetyInputSensor(RogerEntity, BinarySensorEntity):
    """Control unit safety input (on = triggered / interrupted)."""

    entity_description: SafetyInputDescription

    def __init__(self, coordinator: RogerCoordinator, description: SafetyInputDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.io is not None

    @property
    def is_on(self) -> bool | None:
        inp = self.coordinator.data.io.safety.get(self.entity_description.input_name)
        return inp.raw_state in self.entity_description.active_states if inp else None
