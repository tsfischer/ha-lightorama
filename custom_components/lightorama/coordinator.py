"""Polling coordinator: one status request per interval, shared by all entities."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import LorApiError, LorClient
from .const import (
    CONF_PIN,
    CONF_RELOCK_SECONDS,
    DEFAULT_RELOCK_SECONDS,
    DOMAIN,
    FOLLOW_UP_REFRESH_SECONDS,
    SCAN_INTERVAL,
)
from .controls import ControlGate
from .models import LorStatus, MainSequence, parse_main_sequences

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
        # A fresh gate on every setup/reload means controls always start locked.
        self.gate = ControlGate(
            hass,
            pin=entry.options.get(CONF_PIN) or None,
            relock_after=timedelta(seconds=entry.options.get(CONF_RELOCK_SECONDS, DEFAULT_RELOCK_SECONDS)),
        )
        self._sequences_for: tuple[str, datetime | None] | None = None
        self._sequences: tuple[MainSequence, ...] = ()
        self._follow_ups: list[CALLBACK_TYPE] = []

    @callback
    def async_schedule_follow_up_refreshes(self) -> None:
        """Re-check status a few times shortly after a command.

        The real Control Panel applies commands a beat after acknowledging
        them, so the status read right after a command often still shows the
        old state. Without these, the UI would wait for the next regular poll.
        """
        self.async_cancel_follow_up_refreshes()
        for delay in FOLLOW_UP_REFRESH_SECONDS:
            self._follow_ups.append(
                async_call_later(
                    self.hass, delay, HassJob(self._async_follow_up, "lightorama follow-up refresh")
                )
            )

    @callback
    def async_cancel_follow_up_refreshes(self) -> None:
        for cancel in self._follow_ups:
            cancel()
        self._follow_ups.clear()

    async def _async_follow_up(self, _now: datetime) -> None:
        await self.async_refresh()

    async def _async_update_data(self) -> LorStatus:
        try:
            raw = await self.client.get_status()
        except LorApiError as err:
            # UpdateFailed marks all entities unavailable until the next success,
            # and HA logs it once rather than on every poll.
            raise UpdateFailed(str(err)) from err
        status = LorStatus.from_api(raw)
        await self._async_update_sequences(status)
        return replace(status, main_sequences=self._sequences)

    async def _async_update_sequences(self, status: LorStatus) -> None:
        """Fetch the show's song list once per show start (itemIds change then)."""
        key = status.show_key
        if key is None:
            self._sequences_for, self._sequences = None, ()
            return
        if key == self._sequences_for:
            return
        try:
            raw = await self.client.get_main_sequences()
        except LorApiError as err:
            # Not fatal: sensors still work; we'll retry on the next poll.
            _LOGGER.debug("Could not fetch main sequences: %s", err)
            return
        self._sequences_for, self._sequences = key, parse_main_sequences(raw)
