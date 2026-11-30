"""The Light-O-Rama Control Panel integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import LorClient
from .coordinator import LorConfigEntry, LorCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: LorConfigEntry) -> bool:
    """Set up one Control Panel from a config entry (created by the UI flow)."""
    client = LorClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_PORT])
    coordinator = LorCoordinator(hass, entry, client)
    # If the first fetch fails this raises ConfigEntryNotReady, and HA retries
    # setup with backoff — e.g. when HA boots before the show PC.
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LorConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
