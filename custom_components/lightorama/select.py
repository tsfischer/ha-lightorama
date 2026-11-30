"""'Play next' picker: shows the upcoming song; choosing one queues it next.

It only changes what plays *after* the current song, but it still requires
"Show controls" to be unlocked.
"""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .controls import async_run_command
from .coordinator import LorConfigEntry, LorCoordinator
from .entity import LorEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LorPlayNextSelect(entry.runtime_data)])


class LorPlayNextSelect(LorEntity, SelectEntity):
    def __init__(self, coordinator: LorCoordinator) -> None:
        super().__init__(coordinator, "play_next")

    @property
    def available(self) -> bool:
        data = self.coordinator.data
        return super().available and data.show_key is not None and bool(data.main_sequences)

    @property
    def options(self) -> list[str]:
        return list(self.coordinator.data.sequence_choices())

    @property
    def current_option(self) -> str | None:
        nxt = self.coordinator.data.next_sequence
        if nxt is None:
            return None
        for label, seq in self.coordinator.data.sequence_choices().items():
            if seq.item_id == nxt.item_id:
                return label
        return None

    async def async_select_option(self, option: str) -> None:
        seq = self.coordinator.data.sequence_choices().get(option)
        if seq is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_sequence",
                translation_placeholders={"name": option},
            )
        client = self.coordinator.client
        await async_run_command(self.coordinator, lambda: client.play_next(seq.item_id))
