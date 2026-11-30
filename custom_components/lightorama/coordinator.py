"""Polling coordinator: one status request per interval, shared by all entities."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import LorApiError, LorClient
from .const import DOMAIN, SCAN_INTERVAL
from .models import LorStatus

_LOGGER = logging.getLogger(__name__)

# The config entry carries the coordinator in `runtime_data` (modern HA style,
# replaces stashing things in hass.data[DOMAIN]).
type LorConfigEntry = ConfigEntry[LorCoordinator]


class LorCoordinator(DataUpdateCoordinator[LorStatus]):
    """Fetches /v1/player/status for one Control Panel."""

    config_entry: LorConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LorConfigEntry, client: LorClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=SCAN_INTERVAL,
            # Only notify entities when the parsed status actually changed.
            always_update=False,
        )
        self.client = client

    async def _async_update_data(self) -> LorStatus:
        try:
            raw = await self.client.get_status()
        except LorApiError as err:
            # UpdateFailed marks all entities unavailable until the next success,
            # and HA logs it once rather than on every poll.
            raise UpdateFailed(str(err)) from err
        return LorStatus.from_api(raw)
