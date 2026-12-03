"""Passage event: photocell interrupted (from the controller log, needs PIN)."""

from __future__ import annotations

from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import SIGNAL_PASSAGE
from .coordinator import RogerConfigEntry
from .entity import RogerEntity

EVENT_PASSAGE = "passage"


async def async_setup_entry(
    hass: HomeAssistant, entry: RogerConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    if coordinator.has_admin:
        async_add_entities([RogerPassageEvent(coordinator, "passage")])


class RogerPassageEvent(RogerEntity, EventEntity):
    """Fires once per log read with photocell activations (time resolution ~5 s)."""

    _attr_translation_key = "passage"
    _attr_device_class = EventDeviceClass.MOTION
    _attr_event_types = [EVENT_PASSAGE]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_PASSAGE.format(self.coordinator.config_entry.entry_id),
                self._handle_passage,
            )
        )

    @callback
    def _handle_passage(self, activations: int) -> None:
        self._trigger_event(EVENT_PASSAGE, {"activations": activations})
        self.async_write_ha_state()
