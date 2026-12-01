"""Buttons (pedestrian, light) for Roger BConnect."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import GateCommand
from .coordinator import RogerConfigEntry, RogerCoordinator
from .entity import RogerEntity


@dataclass(frozen=True, kw_only=True)
class RogerButtonDescription(ButtonEntityDescription):
    command: GateCommand


BUTTONS = (
    RogerButtonDescription(key="pedestrian", translation_key="pedestrian",
                           icon="mdi:walk", command=GateCommand.PEDESTRIAN),
    RogerButtonDescription(key="light", translation_key="light", icon="mdi:lightbulb",
                           command=GateCommand.LIGHT, entity_registry_enabled_default=False),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: RogerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities(RogerButton(entry.runtime_data, d) for d in BUTTONS)


class RogerButton(RogerEntity, ButtonEntity):
    entity_description: RogerButtonDescription

    def __init__(self, coordinator: RogerCoordinator, description: RogerButtonDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        await self.coordinator.async_send_command(self.entity_description.command)
