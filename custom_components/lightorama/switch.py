"""Audio mute. Locked unless "Show controls" is unlocked."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controls import async_run_command
from .coordinator import LorConfigEntry, LorCoordinator
from .entity import LorEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LorMuteSwitch(entry.runtime_data)])


class LorMuteSwitch(LorEntity, SwitchEntity):
    """On = audio muted."""

    def __init__(self, coordinator: LorCoordinator) -> None:
        super().__init__(coordinator, "mute")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.is_muted

    async def async_turn_on(self, **kwargs: Any) -> None:
        client = self.coordinator.client
        await async_run_command(self.coordinator, lambda: client.set_muted(True))

    async def async_turn_off(self, **kwargs: Any) -> None:
        client = self.coordinator.client
        await async_run_command(self.coordinator, lambda: client.set_muted(False))
