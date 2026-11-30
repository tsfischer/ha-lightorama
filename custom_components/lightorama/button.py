"""Playback buttons. All of them refuse while "Show controls" is locked."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import LorClient
from .const import DOMAIN
from .controls import async_run_command
from .coordinator import LorConfigEntry, LorCoordinator
from .entity import LorEntity
from .models import LorStatus

# Commands go out one at a time.
PARALLEL_UPDATES = 1


def _player_on(s: LorStatus) -> bool:
    return s.player_mode != "disabled"


def _show_running(s: LorStatus) -> bool:
    return s.player_mode == "show" and s.active_show is not None


def _paused(s: LorStatus) -> bool:
    # Resume's behaviour while playing is undocumented, so only offer it when
    # there is actually something to resume.
    return s.player_mode != "disabled" and s.is_paused_any


@dataclass(frozen=True, kw_only=True)
class LorButtonEntityDescription(ButtonEntityDescription):
    press_fn: Callable[[LorClient], Awaitable[None]]
    available_fn: Callable[[LorStatus], bool] = _player_on


BUTTONS: tuple[LorButtonEntityDescription, ...] = (
    LorButtonEntityDescription(key="stop_now", press_fn=lambda c: c.stop("immediately")),
    LorButtonEntityDescription(key="stop_after_song", press_fn=lambda c: c.stop("aftersong")),
    LorButtonEntityDescription(key="pause_now", press_fn=lambda c: c.pause("immediately")),
    LorButtonEntityDescription(key="pause_after_song", press_fn=lambda c: c.pause("aftersong")),
    LorButtonEntityDescription(key="resume", press_fn=lambda c: c.resume(), available_fn=_paused),
    LorButtonEntityDescription(key="skip_forward", press_fn=lambda c: c.skip_forward()),
    LorButtonEntityDescription(
        key="repeat_current", press_fn=lambda c: c.repeat_current(), available_fn=_show_running
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(LorButton(entry.runtime_data, d) for d in BUTTONS)


class LorButton(LorEntity, ButtonEntity):
    entity_description: LorButtonEntityDescription

    def __init__(self, coordinator: LorCoordinator, description: LorButtonEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and self.entity_description.available_fn(self.coordinator.data)

    async def async_press(self) -> None:
        # Don't rely on the UI greying the button out: refuse here too, so an
        # automation or script can't press it at the wrong moment either.
        if not self.entity_description.available_fn(self.coordinator.data):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_available_now",
                translation_placeholders={"name": self.name or self.entity_description.key},
            )
        client = self.coordinator.client
        await async_run_command(self.coordinator, lambda: self.entity_description.press_fn(client))
