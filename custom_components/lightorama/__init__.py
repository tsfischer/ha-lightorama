"""The Light-O-Rama Control Panel integration."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from . import dashboard_help
from .api import LorClient
from .const import DEFAULT_NAME, DOMAIN
from .coordinator import LorConfigEntry, LorCoordinator
from .frontend import async_register_frontend
from .services import async_setup_services

PLATFORMS: list[Platform] = [
    Platform.BUTTON,
    Platform.LOCK,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Set up only through the UI; no YAML configuration.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Once per HA start: register actions and the dashboard strategy."""
    async_setup_services(hass)
    # Serve the custom:lightorama dashboard strategy (frontend/lightorama-strategy.js).
    await async_register_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LorConfigEntry) -> bool:
    """Set up one Control Panel from a config entry (created by the UI flow)."""
    client = LorClient(async_get_clientsession(hass), entry.data[CONF_HOST], entry.data[CONF_PORT])
    coordinator = LorCoordinator(hass, entry, client)
    # If the first fetch fails this raises ConfigEntryNotReady, and HA retries
    # setup with backoff — e.g. when HA boots before the show PC.
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(coordinator.gate.shutdown)
    entry.async_on_unload(coordinator.async_cancel_follow_up_refreshes)
    # Changing options (PIN, relock time) reloads the entry, which re-locks.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_reload(hass: HomeAssistant, entry: LorConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: LorConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: LorConfigEntry) -> None:
    """The display was deleted: drop its "add a dashboard" notification, if still there."""
    dashboard_help.async_dismiss(hass, entry.data.get(CONF_NAME, DEFAULT_NAME))
