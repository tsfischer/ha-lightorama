"""Base entity: ties every entity to the coordinator and one HA device."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LorCoordinator


class LorEntity(CoordinatorEntity[LorCoordinator]):
    """Common bits for Light-O-Rama entities."""

    # Entity names come from translations and are prefixed with the device
    # name, e.g. "Light-O-Rama Current sequence" → sensor.light_o_rama_current_sequence
    _attr_has_entity_name = True

    def __init__(self, coordinator: LorCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="Light-O-Rama",
            manufacturer="Light-O-Rama",
            model="Control Panel",
        )
