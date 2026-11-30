"""Typed view of the Control Panel's status JSON.

Parsing lives here (not in the sensors) so that:
  * every quirk of the real API is handled in one place, and
  * it can be unit-tested against saved real responses without Home Assistant.

Quirks learned from real responses:
  * ``activeShow`` is always present; with no show it is named "No Show".
    ``hasActiveShow`` is the source of truth.
  * ``initializePercentComplete`` is 0 even while a show is running.
  * Every ``upcomingQueue`` item has the same ``startTime`` (≈ the request
    time), so it is NOT when that item will play.
  * Durations are .NET TimeSpans: "00:01:42" or "00:02:03.7800000".
  * The active show is not repeated in ``upcomingShows``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

_TIMESPAN_RE = re.compile(r"^(?:(\d+)\.)?(\d+):(\d{2}):(\d{2})(?:\.(\d+))?$")


def parse_timespan(value: Any) -> timedelta | None:
    """Parse a .NET TimeSpan string ("[d.]HH:MM:SS[.fffffff]")."""
    if not isinstance(value, str):
        return None
    match = _TIMESPAN_RE.match(value.strip())
    if not match:
        return None
    days, hours, minutes, seconds, frac = match.groups()
    return timedelta(
        days=int(days or 0),
        hours=int(hours),
        minutes=int(minutes),
        seconds=int(seconds),
        microseconds=int((frac or "0").ljust(6, "0")[:6]),
    )


def parse_datetime(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp with offset (7-digit fractions allowed)."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


class PlayerStatus(StrEnum):
    """Our summary of what the player is doing (sensor states)."""

    DISABLED = "disabled"
    IDLE = "idle"
    STARTING = "starting"
    WAITING_FOR_TRIGGER = "waiting_for_trigger"
    PLAYING = "playing"
    PAUSED = "paused"
    SHUTTING_DOWN = "shutting_down"


@dataclass(frozen=True)
class LorShow:
    """A show — the active one or a scheduled one."""

    name: str
    start_time: datetime | None
    end_time: datetime | None
    has_started: bool = False
    is_initialized: bool = False
    is_paused: bool = False
    is_shutting_down: bool = False
    is_waiting_for_trigger: bool = False
    is_on_demand: bool = False

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> LorShow:
        return cls(
            name=str(data.get("name") or ""),
            start_time=parse_datetime(data.get("startTime")),
            end_time=parse_datetime(data.get("endTime")),
            has_started=bool(data.get("hasStarted")),
            is_initialized=bool(data.get("isInitialized")),
            is_paused=bool(data.get("isPaused")),
            is_shutting_down=bool(data.get("isShuttingDown")),
            is_waiting_for_trigger=bool(data.get("isWaitingForStartTrigger")),
            is_on_demand=bool(data.get("isOnDemandShow")),
        )


@dataclass(frozen=True)
class LorSequence:
    """An item in the playing or upcoming queue."""

    name: str
    item_id: str | None
    source: str | None
    media_filename: str | None
    start_time: datetime | None
    duration: timedelta | None
    has_error: bool = False
    error_text: str | None = None

    @property
    def end_time(self) -> datetime | None:
        """When this item finishes, assuming it plays straight through."""
        if self.start_time is None or self.duration is None:
            return None
        return self.start_time + self.duration

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> LorSequence:
        return cls(
            name=str(data.get("name") or ""),
            item_id=data.get("itemId"),
            source=data.get("sequenceSource"),
            media_filename=data.get("mediaFilename") or None,
            start_time=parse_datetime(data.get("startTime")),
            duration=parse_timespan(data.get("duration")),
            has_error=bool(data.get("hasError")),
            error_text=data.get("errorText"),
        )


def _items(queue: Any, *, keep_start: bool = True) -> tuple[LorSequence, ...]:
    if not isinstance(queue, dict):
        return ()
    items = tuple(LorSequence.from_api(i) for i in queue.get("items") or [] if isinstance(i, dict))
    if not keep_start:
        # Upcoming startTimes are just "now" and change every poll; dropping
        # them keeps unchanged statuses equal so entities aren't re-written.
        items = tuple(replace(i, start_time=None) for i in items)
    return items


@dataclass(frozen=True)
class MainSequence:
    """A musical sequence of the running show (GET /v1/player/mainSequences).

    item_id is NOT permanent: it changes every time the show starts.
    """

    name: str
    item_id: str
    duration: timedelta | None = None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> MainSequence | None:
        if not data.get("itemId") or not data.get("name"):
            return None
        return cls(
            name=str(data["name"]),
            item_id=str(data["itemId"]),
            duration=parse_timespan(data.get("duration")),
        )


def parse_main_sequences(data: list[dict[str, Any]]) -> tuple[MainSequence, ...]:
    return tuple(seq for item in data if (seq := MainSequence.from_api(item)) is not None)


@dataclass(frozen=True)
class LorStatus:
    """Parsed GET /v1/player/status (+ the running show's song list)."""

    player_mode: str
    playback_state: str
    sync_mode: str | None
    is_paused: bool
    is_muted: bool
    volume_level: int | None
    dimming_level: int | None
    pending_stop_option: str | None
    on_demand_show_active: bool
    active_show: LorShow | None
    upcoming_shows: tuple[LorShow, ...]
    playing: tuple[LorSequence, ...]
    upcoming: tuple[LorSequence, ...]
    upcoming_duration: timedelta | None
    # Filled in by the coordinator from a separate call, once per show start.
    main_sequences: tuple[MainSequence, ...] = ()
    # The untouched response, for diagnostics. Excluded from == so that
    # ever-changing fields like playedDuration don't count as "changed".
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> LorStatus:
        active = data.get("activeShow")
        return cls(
            player_mode=str(data.get("playerMode") or "unknown"),
            playback_state=str(data.get("playbackState") or "unknown"),
            sync_mode=data.get("syncMode"),
            is_paused=bool(data.get("isPaused")),
            is_muted=bool(data.get("isMuted")),
            volume_level=data.get("volumeLevel"),
            dimming_level=data.get("dimmingLevel"),
            pending_stop_option=data.get("pendingStopOption"),
            on_demand_show_active=bool(data.get("onDemandShowActive")),
            active_show=(
                LorShow.from_api(active) if data.get("hasActiveShow") and isinstance(active, dict) else None
            ),
            upcoming_shows=tuple(
                LorShow.from_api(s) for s in data.get("upcomingShows") or [] if isinstance(s, dict)
            ),
            playing=_items(data.get("playingQueue")),
            upcoming=_items(data.get("upcomingQueue"), keep_start=False),
            upcoming_duration=parse_timespan((data.get("upcomingQueue") or {}).get("duration")),
            raw=data,
        )

    @property
    def show_key(self) -> tuple[str, datetime | None] | None:
        """Identifies one run of a show (song itemIds are only valid within it)."""
        if self.player_mode != "show" or self.active_show is None:
            return None
        return (self.active_show.name, self.active_show.start_time)

    def sequence_choices(self) -> dict[str, MainSequence]:
        """Display name → sequence, with duplicate names made unique."""
        choices: dict[str, MainSequence] = {}
        for seq in self.main_sequences:
            label, n = seq.name, 2
            while label in choices:
                label, n = f"{seq.name} ({n})", n + 1
            choices[label] = seq
        return choices

    @property
    def current_sequence(self) -> LorSequence | None:
        return self.playing[0] if self.playing else None

    @property
    def next_sequence(self) -> LorSequence | None:
        return self.upcoming[0] if self.upcoming else None

    @property
    def is_paused_any(self) -> bool:
        return (
            self.is_paused
            or self.playback_state == "paused"
            or bool(self.active_show and self.active_show.is_paused)
        )

    @property
    def current_sequence_end(self) -> datetime | None:
        """When the current item ends (unknown while paused)."""
        seq = self.current_sequence
        if seq is None or self.is_paused_any:
            return None
        return seq.end_time

    def next_scheduled_show(self, now: datetime) -> LorShow | None:
        """First scheduled show that hasn't started yet."""
        for show in self.upcoming_shows:
            if show.start_time is not None and show.start_time > now:
                return show
        return None

    @property
    def player_status(self) -> PlayerStatus:
        if self.player_mode == "disabled":
            return PlayerStatus.DISABLED
        show = self.active_show
        if show is not None and show.is_shutting_down:
            return PlayerStatus.SHUTTING_DOWN
        if self.is_paused_any:
            return PlayerStatus.PAUSED
        if self.playback_state == "playing":
            return PlayerStatus.PLAYING
        if show is not None and show.is_waiting_for_trigger:
            return PlayerStatus.WAITING_FOR_TRIGGER
        if show is not None and not show.is_initialized:
            return PlayerStatus.STARTING
        return PlayerStatus.IDLE
