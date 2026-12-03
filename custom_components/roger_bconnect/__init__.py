"""Roger Technology B74/BConnect integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .api import RogerBConnectClient, RogerError
from .const import CONF_PIN
from .coordinator import RogerConfigEntry, RogerCoordinator

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.COVER,
    Platform.EVENT,
    Platform.SENSOR,
]


async def async_setup_entry(hass: HomeAssistant, entry: RogerConfigEntry) -> bool:
    client = RogerBConnectClient(entry.data[CONF_HOST], pin=entry.data.get(CONF_PIN))
    try:
        info = await client.get_device_info()
    except RogerError as err:
        raise ConfigEntryNotReady(str(err)) from err

    coordinator = RogerCoordinator(hass, entry, client, info)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: RogerConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
