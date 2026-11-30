"""Actions (services) for things that don't fit an entity.

Each takes human-readable names rather than the API's GUIDs (which change
every time a show starts), and each passes through the show-control lock.
"""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .api import LorApiError
from .const import DOMAIN
from .controls import async_run_command
from .coordinator import LorConfigEntry, LorCoordinator

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_OVERRIDE = "override"
ATTR_CUE = "cue"
ATTR_NETWORK = "network"
ATTR_UNIT = "unit"
ATTR_CIRCUIT = "circuit"
ATTR_SEQUENCES = "sequences"

SERVICE_PLAY_OVERRIDE = "play_override"
SERVICE_PLAY_CUE = "play_cue"
SERVICE_FIRE_TRIGGER = "fire_trigger"
SERVICE_SET_QUEUE = "set_queue"

_NETWORK_NAME = re.compile(r"^(regular|aux[a-o])$", re.IGNORECASE)


def _network(value: Any) -> int | str:
    """0–15, or a name like Regular / AuxA."""
    if isinstance(value, str) and _NETWORK_NAME.match(value.strip()):
        return value.strip()
    number = vol.Coerce(int)(value)
    if not 0 <= number <= 15:
        raise vol.Invalid("network must be 0-15, Regular, or AuxA-AuxO")
    return number


def _unit(value: Any) -> str:
    """Unit ID as two hex digits ("0A"), accepting 10, "0A", "0x0A", "a"."""
    try:
        number = value if isinstance(value, int) else int(str(value).strip().removeprefix("0x"), 16)
    except ValueError as err:
        raise vol.Invalid("unit must be a hex unit ID like 0A") from err
    if not 0x01 <= number <= 0xF0:
        raise vol.Invalid("unit must be between 01 and F0")
    return f"{number:02X}"


_BASE = {vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string}
SCHEMAS = {
    SERVICE_PLAY_OVERRIDE: vol.Schema({**_BASE, vol.Required(ATTR_OVERRIDE): cv.string}),
    SERVICE_PLAY_CUE: vol.Schema({**_BASE, vol.Required(ATTR_CUE): cv.string}),
    SERVICE_FIRE_TRIGGER: vol.Schema(
        {
            **_BASE,
            vol.Required(ATTR_NETWORK): _network,
            vol.Required(ATTR_UNIT): _unit,
            vol.Required(ATTR_CIRCUIT): vol.All(vol.Coerce(int), vol.Range(min=1, max=512)),
        }
    ),
    SERVICE_SET_QUEUE: vol.Schema(
        {**_BASE, vol.Required(ATTR_SEQUENCES): vol.All(cv.ensure_list, [cv.string], vol.Length(min=1))}
    ),
}


def _err(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(
        translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders or None
    )


def _coordinator(hass: HomeAssistant, call: ServiceCall) -> LorCoordinator:
    """The targeted Control Panel; optional when only one is set up."""
    entries: list[LorConfigEntry] = hass.config_entries.async_loaded_entries(DOMAIN)
    if entry_id := call.data.get(ATTR_CONFIG_ENTRY_ID):
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            raise _err("entry_not_loaded")
        return entry.runtime_data
    if not entries:
        raise _err("entry_not_loaded")
    if len(entries) > 1:
        raise _err("entry_required")
    return entries[0].runtime_data


async def _fetch(fetch):
    try:
        return await fetch()
    except LorApiError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_failed",
            translation_placeholders={"error": str(err)},
        ) from err


def _find(items: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    wanted = name.strip().casefold()
    return next((i for i in items if str(i.get("name", "")).strip().casefold() == wanted), None)


async def _play_override(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator = _coordinator(hass, call)
    coordinator.gate.require_unlocked()  # fail fast, before any request
    overrides = await _fetch(coordinator.client.get_overrides)
    match = _find(overrides, call.data[ATTR_OVERRIDE])
    if match is None:
        raise _err(
            "override_not_found",
            name=call.data[ATTR_OVERRIDE],
            available=", ".join(o.get("name", "?") for o in overrides) or "none",
        )
    await async_run_command(coordinator, lambda: coordinator.client.play_override(match["id"]))


async def _play_cue(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator = _coordinator(hass, call)
    coordinator.gate.require_unlocked()
    cues = [c for c in await _fetch(coordinator.client.get_cue_list) if c.get("isActive")]
    match = _find(cues, call.data[ATTR_CUE])
    if match is None:
        raise _err(
            "cue_not_found",
            name=call.data[ATTR_CUE],
            available=", ".join(c.get("name", "?") for c in cues) or "none",
        )
    await async_run_command(coordinator, lambda: coordinator.client.play_cue(match["id"]))


async def _fire_trigger(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator = _coordinator(hass, call)
    network, unit, circuit = call.data[ATTR_NETWORK], call.data[ATTR_UNIT], call.data[ATTR_CIRCUIT]
    await async_run_command(coordinator, lambda: coordinator.client.trigger(network, unit, circuit))


async def _set_queue(hass: HomeAssistant, call: ServiceCall) -> None:
    coordinator = _coordinator(hass, call)
    coordinator.gate.require_unlocked()
    # Fresh list: itemIds are only valid for the current run of the show.
    sequences = await _fetch(coordinator.client.get_main_sequences)
    ids: list[str] = []
    for name in call.data[ATTR_SEQUENCES]:
        match = _find(sequences, name)
        if match is None:
            raise _err("unknown_sequence", name=name)
        ids.append(match["itemId"])
    await async_run_command(coordinator, lambda: coordinator.client.reset_queue(ids))


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register actions once for the whole integration (not per entry)."""
    handlers = {
        SERVICE_PLAY_OVERRIDE: _play_override,
        SERVICE_PLAY_CUE: _play_cue,
        SERVICE_FIRE_TRIGGER: _fire_trigger,
        SERVICE_SET_QUEUE: _set_queue,
    }
    for name, handler in handlers.items():

        async def _handle(call: ServiceCall, handler=handler) -> None:
            await handler(hass, call)

        hass.services.async_register(DOMAIN, name, _handle, schema=SCHEMAS[name])
