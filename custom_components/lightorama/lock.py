"""The "Show controls" lock: step one before any command is accepted."""

from __future__ import annotations

from typing import Any

from homeassistant.components.lock import ATTR_CODE, LockEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LorConfigEntry, LorCoordinator
from .entity import LorEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([LorControlLock(entry.runtime_data)])


class LorControlLock(LorEntity, LockEntity):
    """Locked = all show commands are refused."""

    def __init__(self, coordinator: LorCoordinator) -> None:
        super().__init__(coordinator, "show_controls")
        self._gate = coordinator.gate

    @property
    def available(self) -> bool:
        # You can lock/unlock even while the show PC is unreachable.
        return True

    @property
    def code_format(self) -> str | None:
        # With a PIN set, HA's UI asks for a code and validates its format.
        return r"^\d+$" if self._gate.requires_pin else None

    @property
    def is_locked(self) -> bool:
        return not self._gate.is_unlocked

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "unlocked_until": self._gate.unlocked_until if self._gate.is_unlocked else None,
            "relock_after_seconds": int(self._gate.relock_after.total_seconds()),
            "pin_required": self._gate.requires_pin,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._gate.add_listener(self.async_write_ha_state))

    async def async_unlock(self, **kwargs: Any) -> None:
        self._gate.unlock(kwargs.get(ATTR_CODE))

    async def async_lock(self, **kwargs: Any) -> None:
        # With a PIN set, HA's dialog asks for a code when locking too, so
        # check it: silently accepting a wrong code would look like a bug.
        # (Automatic re-locking doesn't come through here and needs no code.)
        self._gate.check_pin(kwargs.get(ATTR_CODE))
        self._gate.lock()
