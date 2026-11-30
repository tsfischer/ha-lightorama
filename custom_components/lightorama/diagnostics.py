"""'Download diagnostics' on the device page: the raw status response.

Handy for comparing the real Control Panel against the mock.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .coordinator import LorConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: LorConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), {CONF_HOST}),
        "last_update_success": coordinator.last_update_success,
        "status": coordinator.data.raw if coordinator.data else None,
    }
