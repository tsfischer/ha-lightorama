"""Master volume and master dimmer (0–100). Locked unless "Show controls" is unlocked."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import LorClient
from .controls import async_run_command
from .coordinator import LorConfigEntry, LorCoordinator
from .entity import LorEntity
from .models import LorStatus

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class LorNumberEntityDescription(NumberEntityDescription):
    value_fn: Callable[[LorStatus], int | None]
    set_fn: Callable[[LorClient, int], Awaitable[None]]


NUMBERS: tuple[LorNumberEntityDescription, ...] = (
    LorNumberEntityDescription(
        key="volume",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.volume_level,
        set_fn=lambda c, v: c.set_volume(v),
    ),
    LorNumberEntityDescription(
        key="master_dimmer",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.dimming_level,
        set_fn=lambda c, v: c.set_dimming(v),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(LorNumber(entry.runtime_data, d) for d in NUMBERS)


class LorNumber(LorEntity, NumberEntity):
    entity_description: LorNumberEntityDescription

    def __init__(self, coordinator: LorCoordinator, description: LorNumberEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> int | None:
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_set_native_value(self, value: float) -> None:
        client = self.coordinator.client
        level = round(value)
        await async_run_command(self.coordinator, lambda: self.entity_description.set_fn(client, level))
