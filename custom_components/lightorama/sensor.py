"""Read-only sensors for the Light-O-Rama Control Panel."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .const import MAX_LIST_ATTRIBUTE, MAX_UPCOMING_SHOWS_ATTRIBUTE
from .coordinator import LorConfigEntry
from .entity import LorEntity
from .models import LorSequence, LorShow, LorStatus, PlayerStatus

# The coordinator already serializes updates; sensors never call the API.
PARALLEL_UPDATES = 0


def _seconds(value: timedelta | None) -> float | None:
    return round(value.total_seconds(), 2) if value is not None else None


def _sequence_attrs(seq: LorSequence | None) -> dict[str, Any]:
    if seq is None:
        return {}
    return {
        "media_filename": seq.media_filename,
        "source": seq.source,
        "duration": _seconds(seq.duration),
        "has_error": seq.has_error,
        "error_text": seq.error_text,
    }


def _show_attrs(show: LorShow | None) -> dict[str, Any]:
    if show is None:
        return {}
    return {
        "start_time": show.start_time,
        "end_time": show.end_time,
        "on_demand": show.is_on_demand,
    }


def _player_attrs(s: LorStatus) -> dict[str, Any]:
    return {
        "player_mode": s.player_mode,
        "playback_state": s.playback_state,
        "sync_mode": s.sync_mode,
        "pending_stop_option": s.pending_stop_option,
        "on_demand_show_active": s.on_demand_show_active,
    }


def _current_attrs(s: LorStatus) -> dict[str, Any]:
    seq = s.current_sequence
    if seq is None:
        return {}
    # start/end are stable for the life of the song, so they don't spam the
    # recorder the way played/remaining durations would.
    return {**_sequence_attrs(seq), "start_time": seq.start_time, "end_time": s.current_sequence_end}


def _next_attrs(s: LorStatus) -> dict[str, Any]:
    if s.next_sequence is None:
        return {}
    return {
        **_sequence_attrs(s.next_sequence),
        # upcomingQueue startTimes are meaningless (all ≈ now), so the useful
        # estimate is "when the current song ends".
        "estimated_start": s.current_sequence_end,
        "queue_length": len(s.upcoming),
        "queue_duration": _seconds(s.upcoming_duration),
        "queue": [q.name for q in s.upcoming[:MAX_LIST_ATTRIBUTE]],
    }


def _next_show(s: LorStatus) -> LorShow | None:
    return s.next_scheduled_show(dt_util.now())


def _next_show_attrs(s: LorStatus) -> dict[str, Any]:
    show = _next_show(s)
    if show is None:
        return {}
    now = dt_util.now()
    later = [u for u in s.upcoming_shows if u.start_time and u.start_time > now]
    return {
        **_show_attrs(show),
        "upcoming": [
            {"name": u.name, "start_time": u.start_time, "end_time": u.end_time}
            for u in later[:MAX_UPCOMING_SHOWS_ATTRIBUTE]
        ],
    }


@dataclass(frozen=True, kw_only=True)
class LorSensorEntityDescription(SensorEntityDescription):
    """Describes a sensor as two small functions over the parsed status."""

    value_fn: Callable[[LorStatus], StateType | datetime]
    attr_fn: Callable[[LorStatus], dict[str, Any]] | None = None


SENSORS: tuple[LorSensorEntityDescription, ...] = (
    LorSensorEntityDescription(
        key="player_status",
        device_class=SensorDeviceClass.ENUM,
        options=[s.value for s in PlayerStatus],
        value_fn=lambda s: s.player_status.value,
        attr_fn=_player_attrs,
    ),
    LorSensorEntityDescription(
        key="active_show",
        value_fn=lambda s: s.active_show.name if s.active_show else None,
        attr_fn=lambda s: _show_attrs(s.active_show),
    ),
    LorSensorEntityDescription(
        # When the running show is scheduled to end (on-demand shows have no end).
        key="active_show_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda s: s.active_show.end_time if s.active_show else None,
    ),
    LorSensorEntityDescription(
        key="current_sequence",
        value_fn=lambda s: s.current_sequence.name if s.current_sequence else None,
        attr_fn=_current_attrs,
    ),
    LorSensorEntityDescription(
        key="current_sequence_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda s: s.current_sequence_end,
    ),
    LorSensorEntityDescription(
        key="next_sequence",
        value_fn=lambda s: s.next_sequence.name if s.next_sequence else None,
        attr_fn=_next_attrs,
    ),
    LorSensorEntityDescription(
        key="next_scheduled_show",
        value_fn=lambda s: show.name if (show := _next_show(s)) else None,
        attr_fn=_next_show_attrs,
    ),
    LorSensorEntityDescription(
        key="next_show_start",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda s: show.start_time if (show := _next_show(s)) else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(LorSensor(coordinator, description) for description in SENSORS)


class LorSensor(LorEntity, SensorEntity):
    """A sensor whose value comes from the shared status."""

    entity_description: LorSensorEntityDescription

    def __init__(self, coordinator, description: LorSensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attr_fn is None:
            return None
        return self.entity_description.attr_fn(self.coordinator.data)
