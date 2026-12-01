#!/usr/bin/env python3
"""Mock Light-O-Rama Control Panel REST API (v1).

Mimics the endpoints documented at
https://www1.lightorama.com/help/rest-api-reference.htm closely enough to
develop and test the Home Assistant integration without a real show PC.

Response shapes are modelled on real Control Panel responses (see the
fixtures in tests/fixtures/). Behaviour the docs don't describe (what PUT
endpoints return, error codes, live-mode queue contents) is a best guess and
is marked "GUESS" below.

Design note: the mock has no background timers. Every request first calls
``MockPlayer.advance()``, which works out what *would* have happened since
the last request (songs ending, shows starting/ending on schedule). That keeps
it deterministic, and lets tests drive time with a fake clock.

Run it:
    uv run --with aiohttp mock_server/lor_mock.py --port 8888
    uv run --with aiohttp mock_server/lor_mock.py --fake-now 17:29:30   # just before Main Show
    uv run --with aiohttp mock_server/lor_mock.py --speed 20           # time runs 20x fast
"""

from __future__ import annotations

import argparse
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from aiohttp import web

_LOGGER = logging.getLogger("lor_mock")

# --------------------------------------------------------------------------
# Sample data — taken from a real Control Panel's playlist.
# (name, media filename, duration in seconds)
# --------------------------------------------------------------------------
SEQUENCES: list[tuple[str, str, float]] = [
    ("01Rockin Around", "01Rockin Around.mp3", 123.78),
    ("P1offhours", "p1l&l.mp3", 34.33),
    ("02ISawThreeShips", "02I Saw Three Ships.mp3", 102),
    ("03Hallalujah", "03Hallelujah.mp3", 269),
    ("04Frosty", "04Frosty.mp3", 114.74),
    ("05BlueChristmas", "05Blue Christmas.mp3", 208.26),
    ("p2offhours", "p2JB.mp3", 32.63),
    ("06FelizNavidad", "06Feliz Navidad.mp3", 183),
    ("07ChristIsBorn", "07Christ Is Born.mp3", 193.7),
    ("09PleaseComeHome", "09Please Come Home For Christ.mp3", 171),
    ("10HaveYourself", "10Have Yourself A Merry Littl.mp3", 175.78),
    ("p3offhours", "p3ItCam.mp3", 40.42),
    ("11ChristmasTimeIsHere", "11Christmas Time Is Here.mp3", 201.18),
    ("12MyLittleDrum", "12My Little Drum.mp3", 186),
    ("14HomeForTheHolidays", "14Home For The Holidays.mp3", 156.32),
    ("p4offhours", "p4interlude.mp3", 34.43),
    ("15AngelsWeHaveHeard", "15AngelsWeHaveHeard.mp3", 148),
    ("16ChristmasIsComing", "16Christmas Is Coming.mp3", 201),
    ("17OComeAllYeFaithful", "17O Come All Ye Faithful.mp3", 141),
    ("18StilleNacht", "18Stille Nacht.mp3", 310),
    ("p5offhours", "p5Xmascom.mp3", 33.5),
    ("19BreathOfHeaven", "19Breath Of Heaven (Mary's So.mp3", 324),
    ("20InAManger", "20In a Manger.mp3", 102),
    ("21WeNeedJesus", "21We Need Jesus.mp3", 244),
]

# Weekly schedule, keyed by weekday (Monday=0): (show name, start, end).
_WEEKNIGHT = [("offhours", "07:00", "17:27"), ("Main Show", "17:30", "21:30")]
SCHEDULE: dict[int, list[tuple[str, str, str]]] = {
    0: _WEEKNIGHT,
    1: _WEEKNIGHT,
    2: _WEEKNIGHT,
    3: _WEEKNIGHT,
    4: [("offhours", "07:00", "17:22"), ("Weekend Show 0", "17:25", "22:00")],
    5: [("offhours", "07:00", "17:22"), ("Weekend Show 0", "17:25", "22:00")],
    6: [("offhours", "07:00", "17:22"), ("Weekend Show 0", "17:25", "21:30")],
}
UPCOMING_SHOW_COUNT = 14

OVERRIDES: list[dict[str, Any]] = [
    {"name": "All Lights Off", "seconds": 20.0},
    {"name": "Radio Station Reminder", "seconds": 30.0},
]

CUES: list[dict[str, Any]] = [
    {"name": "Warm White Wash", "isActive": True, "seconds": 60.0},
    {"name": "Candy Cane Chase", "isActive": True, "seconds": 45.0},
    {"name": "Retired Cue", "isActive": False, "seconds": 30.0},
]

STOP_OPTIONS = ("immediately", "aftersong")


# --------------------------------------------------------------------------
# Formatting helpers that match the Control Panel's (.NET) output.
# --------------------------------------------------------------------------
def fmt_span(seconds: float) -> str:
    """Format like a .NET TimeSpan: 00:02:03.7800000, or 00:01:42 if whole."""
    ticks = round(max(seconds, 0) * 10_000_000)
    whole, frac = divmod(ticks, 10_000_000)
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    out = f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{out}.{frac:07d}" if frac else out


def fmt_time(dt: datetime | None, *, precise: bool = False) -> str | None:
    if dt is None:
        return None
    return dt.isoformat(timespec="microseconds" if precise else "seconds")


def _new_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Sequence:
    name: str
    media: str | None
    seconds: float
    item_id: str = ""


@dataclass
class QueueEntry:
    seq: Sequence
    source: str = "showMusical"
    entry_id: str = ""

    def __post_init__(self) -> None:
        self.entry_id = self.entry_id or _new_id()


@dataclass
class ShowInstance:
    name: str
    start: datetime | None
    end: datetime | None
    on_demand: bool = False
    shutting_down: bool = False


class MockError(Exception):
    """Like the real API: a status code and an empty body (message is only logged).

    Confirmed against a real Control Panel: 400 for a command it can't carry
    out, 404 for a read that needs a running show when there isn't one.
    """

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


# --------------------------------------------------------------------------
# The simulated player.
# --------------------------------------------------------------------------
class MockPlayer:
    def __init__(
        self,
        *,
        now_fn: Callable[[], datetime] | None = None,
        mode: str = "show",
        auto_schedule: bool = True,
        command_lag: float = 0.0,
    ) -> None:
        self.now_fn = now_fn or (lambda: datetime.now().astimezone())
        self.mode = mode
        self.auto_schedule = auto_schedule
        # Real Control Panels apply commands a beat after acknowledging them:
        # for this many seconds after a command, /status still reports the
        # state from just before it.
        self.command_lag = command_lag
        self._stale_status: dict[str, Any] | None = None
        self._stale_until: datetime | None = None
        self.volume = 56
        self.dimming = 100
        self.muted = False
        self.sync_mode = "leader"

        self.sequences = [Sequence(n, m, s) for n, m, s in SEQUENCES]
        self.overrides = [
            {
                "id": _new_id(),
                "name": o["name"],
                "seq": Sequence(o["name"], None, o["seconds"], _new_id()),
            }
            for o in OVERRIDES
        ]
        self.cues = [{"id": _new_id(), **c} for c in CUES]

        self.show: ShowInstance | None = None
        self.current: QueueEntry | None = None
        self.current_start: datetime | None = None
        self.paused_at: datetime | None = None
        self.upcoming: list[QueueEntry] = []
        self.pending_stop: str | None = None
        # What /status reports as pendingStopOption. Real API: "immediately"
        # after a pause, "afterSong" (capital S) after stop/pause after song.
        self.pending_option: str | None = None
        self.pending_pause = False
        self.last_cue_index = -1
        self.last_trigger: str | None = None
        # Scheduled show instances the user stopped; don't restart them.
        self._stopped: set[tuple[str, datetime]] = set()

    # ---- schedule --------------------------------------------------------
    def scheduled_shows(self, now: datetime, days: int = 8) -> list[ShowInstance]:
        tz = now.tzinfo
        out: list[ShowInstance] = []
        for offset in range(-1, days):
            day = (now + timedelta(days=offset)).date()
            for name, start, end in SCHEDULE.get(day.weekday(), []):
                s = datetime.combine(day, datetime.strptime(start, "%H:%M").time(), tz)
                e = datetime.combine(day, datetime.strptime(end, "%H:%M").time(), tz)
                out.append(ShowInstance(name, s, e))
        return sorted(out, key=lambda inst: inst.start)

    # ---- time simulation -------------------------------------------------
    @property
    def paused(self) -> bool:
        return self.paused_at is not None

    def advance(self) -> None:
        """Catch the simulation up to 'now'."""
        now = self.now_fn()
        if self.mode == "live":
            if self.current and not self.paused and self._current_end() <= now:
                self.current = None
            return
        if self.mode != "show":
            return
        if self.show is None:
            if self.auto_schedule:
                for inst in self.scheduled_shows(now):
                    key = (inst.name, inst.start)
                    if inst.start <= now < inst.end and key not in self._stopped:
                        self._start_show(inst, now)
                        break
            return
        if self.paused:
            if self.show.end and now >= self.show.end:
                self._end_show()
            return
        while self.current is not None:
            end = self._current_end()
            if now < end:
                break
            if self.pending_stop == "aftersong" or (self.show.end is not None and end >= self.show.end):
                self._end_show()
                return
            self._play_next(start=end)
            if self.pending_pause:
                self.pending_pause = False
                self.paused_at = end
        # Past the scheduled end with a song still playing: LOR lets it finish.
        if self.current is not None and self.show.end is not None and now >= self.show.end:
            self._begin_shutdown(self.show.end)

    def _begin_shutdown(self, at: datetime) -> None:
        """Real API while finishing the last song: isShuttingDown, playbackState
        "stopping", an empty upcoming queue, and endTime = when shutdown began
        (the song may run past it)."""
        if self.show is None or self.show.shutting_down:
            return
        self.show.shutting_down = True
        if self.show.end is None or at < self.show.end:
            self.show.end = at
        self.upcoming = []

    def _current_end(self) -> datetime:
        assert self.current and self.current_start
        return self.current_start + timedelta(seconds=self.current.seq.seconds)

    def _start_show(self, inst: ShowInstance, now: datetime) -> None:
        _LOGGER.info("Starting show %s", inst.name)
        # Real quirk: itemIds change every time a show starts.
        for seq in self.sequences:
            seq.item_id = _new_id()
        self.show = inst
        self.pending_stop = None
        self.pending_pause = False
        self.pending_option = None
        self.paused_at = None
        self.upcoming = []
        self._play_next(start=now)

    def _end_show(self) -> None:
        if self.show is None:
            return
        _LOGGER.info("Show %s ended", self.show.name)
        if self.show.start is not None:
            self._stopped.add((self.show.name, self.show.start))
        self.show = None
        self.current = None
        self.current_start = None
        self.paused_at = None
        self.upcoming = []
        self.pending_stop = None
        self.pending_pause = False
        self.pending_option = None

    def _play_next(self, start: datetime) -> None:
        if not self.upcoming:
            # Musical section loops until the show's end time.
            self.upcoming = [QueueEntry(seq) for seq in self.sequences]
        self.current = self.upcoming.pop(0)
        self.current_start = start

    def _seq_by_item_id(self, item_id: str) -> Sequence:
        for seq in self.sequences:
            if seq.item_id == item_id:
                return seq
        raise MockError(400, f"Unknown sequence id {item_id}")

    def _require_mode(self, mode: str) -> None:
        if self.mode != mode:
            raise MockError(400, f"Player is not in '{mode}' mode")

    def _require_show(self, *, status: int = 400) -> None:
        """Commands answer 400 without a show; reads like mainSequences answer 404."""
        self._require_mode("show")
        if self.show is None:
            raise MockError(status, "No active show")

    # ---- commands --------------------------------------------------------
    def stop(self, option: str) -> None:
        if option not in STOP_OPTIONS:
            raise MockError(400, f"Invalid stop option {option}")
        if self.mode == "live":
            self.current = None
            return
        if self.show is None:
            return
        if option == "immediately":
            self._end_show()
        else:
            self._begin_shutdown(self.now_fn())
            self.pending_stop = "aftersong"
            self.pending_option = "afterSong"

    def pause(self, option: str) -> None:
        if option not in STOP_OPTIONS:
            raise MockError(400, f"Invalid pause option {option}")
        if self.current is None or self.paused:
            return
        if option == "immediately":
            self.paused_at = self.now_fn()
            self.pending_option = "immediately"
        else:
            self.pending_pause = True
            self.pending_option = "afterSong"

    def resume(self) -> None:
        self.pending_pause = False
        self.pending_option = None
        if self.paused_at is not None and self.current_start is not None:
            self.current_start += self.now_fn() - self.paused_at
        self.paused_at = None

    def skip_forward(self) -> None:
        now = self.now_fn()
        if self.mode == "live":
            idx = self.last_cue_index + 1
            playable = [i for i, c in enumerate(self.cues) if c["isActive"] and i >= idx]
            if playable:
                self._play_cue(playable[0])
            else:
                self.current = None
            return
        if self.mode != "show" or self.show is None:
            return  # real API: 200, nothing happens
        self.paused_at = None
        self._play_next(start=now)

    def repeat_current(self) -> None:
        self._require_show()
        if self.current is None or self.current.source != "showMusical":
            return
        if self.upcoming and self.upcoming[0].seq is self.current.seq:
            return
        self.upcoming.insert(0, QueueEntry(self.current.seq))

    def play_next(self, item_id: str) -> None:
        self._require_show()
        seq = self._seq_by_item_id(item_id)
        for i, entry in enumerate(self.upcoming):
            if entry.seq is seq:
                self.upcoming.insert(0, self.upcoming.pop(i))
                return
        self.upcoming.insert(0, QueueEntry(seq))

    def reset_queue(self, ids: list[str]) -> None:
        self._require_show()
        seqs = [self._seq_by_item_id(i) for i in ids]
        self.upcoming = [QueueEntry(s) for s in seqs]

    def play_override(self, override_id: str) -> None:
        self._require_show()
        for o in self.overrides:
            if o["id"] == override_id:
                self.current = QueueEntry(o["seq"], source="override")
                self.current_start = self.now_fn()
                self.paused_at = None
                return
        raise MockError(400, f"Unknown override id {override_id}")

    def play_cue(self, cue_id: str) -> None:
        self._require_mode("live")
        for i, cue in enumerate(self.cues):
            if cue["id"] == cue_id:
                if not cue["isActive"]:
                    raise MockError(400, f"Cue {cue['name']} is not active")
                self._play_cue(i)
                return
        raise MockError(400, f"Unknown cue id {cue_id}")

    def _play_cue(self, index: int) -> None:
        cue = self.cues[index]
        # GUESS: how a playing cue appears in playingQueue is undocumented.
        self.current = QueueEntry(Sequence(cue["name"], None, cue["seconds"], cue["id"]), source="cueList")
        self.current_start = self.now_fn()
        self.paused_at = None
        self.last_cue_index = index

    def trigger(self, spec: str) -> None:
        try:
            network, unit, circuit = spec.split("-")
            if network.isdigit():
                if not 0 <= int(network) <= 15:
                    raise ValueError
            elif not network.isalpha():
                raise ValueError
            if not 0x01 <= int(unit, 16) <= 0xF0:
                raise ValueError
            if not 1 <= int(circuit) <= 512:
                raise ValueError
        except ValueError as err:
            raise MockError(400, f"Invalid trigger {spec}") from err
        self.last_trigger = spec
        _LOGGER.info("Trigger %s", spec)

    def start_on_demand(self, name: str) -> None:
        self._require_mode("show")
        self._end_show()
        self._start_show(ShowInstance(name, None, None, on_demand=True), self.now_fn())

    def run_show(self, name: str, minutes: float) -> None:
        """Start a show now that ends after `minutes`, like a scheduled show
        (it has start and end times, unlike an on-demand show). Handy for
        demos and screenshots on the real clock."""
        self._require_mode("show")
        self._end_show()
        start = self.now_fn().replace(second=0, microsecond=0)
        self._start_show(ShowInstance(name, start, start + timedelta(minutes=minutes)), self.now_fn())

    def resume_schedule(self) -> None:
        """Forget shows stopped by hand, so the current scheduled show (if any)
        starts again with its normal end time. Stands in for restarting it in
        the real Control Panel, which the REST API can't do."""
        self._stopped.clear()
        self.advance()

    def set_mode(self, mode: str) -> None:
        if mode not in ("disabled", "show", "live"):
            raise MockError(400, f"Invalid mode {mode}")
        self._end_show()
        self.current = None
        self.mode = mode

    # ---- JSON views ------------------------------------------------------
    def _entry_json(self, entry: QueueEntry, start: datetime, played: float) -> dict[str, Any]:
        seq = entry.seq
        return {
            "id": entry.entry_id,
            "itemId": seq.item_id,
            "name": seq.name,
            "hasMediaFile": seq.media is not None,
            "mediaFilename": seq.media or "",
            "sequenceSource": entry.source,
            "startTime": fmt_time(start, precise=True),
            "duration": fmt_span(seq.seconds),
            "playedDuration": fmt_span(played),
            "remainingDuration": fmt_span(seq.seconds - played),
            "isPauseOnStart": False,
            "isPauseOnEnd": False,
            "isTimeDelay": False,
            "hasError": False,
            "errorText": None,
        }

    @staticmethod
    def _show_json(inst: ShowInstance | None, *, active: bool, paused: bool = False) -> dict[str, Any]:
        return {
            "name": inst.name if inst else "No Show",
            "startTime": fmt_time(inst.start) if inst else None,
            "endTime": fmt_time(inst.end) if inst else None,
            "isShuttingDown": bool(inst and inst.shutting_down),
            "hasStarted": active,
            "isInitialized": active,
            # Real Control Panel reports 0 even for a running show.
            "initializePercentComplete": 0,
            "isPaused": paused,
            "isInterrupted": False,
            "isStopped": False,
            "isWaitingForStartTrigger": False,
            "isOnDemandShow": bool(inst and inst.on_demand),
        }

    def _cue_json(self, cue: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": cue["id"],
            "name": cue["name"],
            "isActive": cue["isActive"],
            "notes": "",
            "lightsOffAtEnd": False,
            "repeatTimes": 0,
            "markIn": None,
            "markOut": None,
            "timeCode": None,
            "autoFollow": False,
        }

    def status(self) -> dict[str, Any]:
        now = self.now_fn()
        playing_items: list[dict[str, Any]] = []
        upcoming_items: list[dict[str, Any]] = []
        if self.current is not None and self.current_start is not None:
            ref = self.paused_at or now
            played = min((ref - self.current_start).total_seconds(), self.current.seq.seconds)
            playing_items.append(self._entry_json(self.current, self.current_start, played))
        # Real quirk: every upcoming item's startTime is "now".
        upcoming_items = [self._entry_json(e, now, 0) for e in self.upcoming]

        # Values seen from a real Control Panel: playing, paused, stopping, stopped.
        if self.current is None:
            state = "stopped"
        elif self.paused:
            state = "paused"
        elif self.show is not None and self.show.shutting_down:
            state = "stopping"
        else:
            state = "playing"

        upcoming_shows = (
            [
                inst
                for inst in self.scheduled_shows(now)
                if inst.start > now and not (self.show and self.show.start == inst.start)
            ][:UPCOMING_SHOW_COUNT]
            if self.mode == "show"
            else []
        )

        def total(items: list[dict[str, Any]], seconds: list[float]) -> str:
            return fmt_span(sum(seconds)) if items else "00:00:00"

        return {
            "playerMode": self.mode,
            "syncMode": self.sync_mode,
            "playbackState": state,
            "isPaused": self.paused,
            "isStopped": self.current is None,
            "isLooping": False,
            "isPlayingVideoMedia": False,
            "isMuted": self.muted,
            "volumeLevel": self.volume,
            "dimmingLevel": self.dimming,
            "pendingStopOption": self.pending_option,
            "onDemandShowActive": bool(self.show and self.show.on_demand),
            "activeShow": self._show_json(self.show, active=self.show is not None, paused=self.paused),
            "hasActiveShow": self.show is not None,
            "hasVideoMedia": False,
            "upcomingShows": [self._show_json(i, active=False) for i in upcoming_shows],
            "playingQueue": {
                "items": playing_items,
                "duration": total(playing_items, [self.current.seq.seconds] if self.current else []),
            },
            "upcomingQueue": {
                "items": upcoming_items,
                "duration": total(upcoming_items, [e.seq.seconds for e in self.upcoming]),
            },
            "cueList": [self._cue_json(c) for c in self.cues] if self.mode == "live" else [],
            "selectedCues": [],
            "lastSelectedCueIndex": self.last_cue_index if self.mode == "live" else -1,
        }

    def main_sequences(self) -> list[dict[str, Any]]:
        self._require_show(status=404)  # real API: 404, empty body, without a show
        return [
            {
                "itemId": s.item_id,
                "name": s.name,
                "source": "showMusical",
                "hasError": False,
                "duration": fmt_span(s.seconds),
                "hasMediaFile": s.media is not None,
                "mediaFilename": s.media or "",
            }
            for s in self.sequences
        ]

    def overrides_json(self) -> list[dict[str, Any]]:
        self._require_show(status=404)
        return [
            {
                "id": o["id"],
                "name": o["name"],
                "type": "playImmediately",
                "sequences": [
                    {
                        "id": o["seq"].item_id,
                        "name": o["seq"].name,
                        "lightsOffAtEnd": False,
                        "runTimes": 1,
                        "repeatTimes": 0,
                        "markIn": None,
                        "markOut": None,
                    }
                ],
            }
            for o in self.overrides
        ]

    def cue_list(self) -> list[dict[str, Any]]:
        # Real API: in Show mode this is just an empty list (200), not an error.
        if self.mode != "live":
            return []
        return [self._cue_json(c) for c in self.cues]


# --------------------------------------------------------------------------
# HTTP layer.
# --------------------------------------------------------------------------
PLAYER_KEY: web.AppKey[MockPlayer] = web.AppKey("player", MockPlayer)


def _int_0_100(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError as err:
        raise MockError(400, f"Not an integer: {raw}") from err
    if not 0 <= value <= 100:
        raise MockError(400, f"Out of range 0-100: {value}")
    return value


def _bool(raw: str) -> bool:
    if raw.lower() not in ("true", "false"):
        raise MockError(400, f"Not true/false: {raw}")
    return raw.lower() == "true"


def create_app(player: MockPlayer | None = None) -> web.Application:
    player = player or MockPlayer()

    @web.middleware
    async def simulate(request: web.Request, handler: Callable[..., Any]) -> web.StreamResponse:
        player.advance()
        if player.command_lag and request.method in ("PUT", "POST") and request.path.startswith("/v1/"):
            player._stale_status = player.status()
            player._stale_until = player.now_fn() + timedelta(seconds=player.command_lag)
        try:
            return await handler(request)
        except MockError as err:
            _LOGGER.info("%s %s -> %s (%s)", request.method, request.path, err.status, err)
            return web.Response(status=err.status)

    routes = web.RouteTableDef()
    ok = lambda: web.Response(status=200)

    @routes.get("/v1/player/status")
    async def status(_: web.Request) -> web.Response:
        if player._stale_until is not None and player.now_fn() < player._stale_until:
            return web.json_response(player._stale_status)
        return web.json_response(player.status())

    @routes.get("/v1/player/isMuted")
    async def get_muted(_: web.Request) -> web.Response:
        return web.json_response({"isMuted": player.muted})

    @routes.put("/v1/player/isMuted/{enabled}")
    async def set_muted(r: web.Request) -> web.Response:
        player.muted = _bool(r.match_info["enabled"])
        return ok()

    @routes.get("/v1/player/volumeLevel")
    async def get_volume(_: web.Request) -> web.Response:
        return web.json_response({"volumeLevel": player.volume})

    @routes.put("/v1/player/volumeLevel/{value}")
    async def set_volume(r: web.Request) -> web.Response:
        player.volume = _int_0_100(r.match_info["value"])
        return ok()

    @routes.get("/v1/player/dimmingLevel")
    async def get_dimming(_: web.Request) -> web.Response:
        return web.json_response({"dimmingLevel": player.dimming})

    @routes.put("/v1/player/dimmingLevel/{value}")
    async def set_dimming(r: web.Request) -> web.Response:
        player.dimming = _int_0_100(r.match_info["value"])
        return ok()

    @routes.put("/v1/player/stop/{option}")
    async def stop(r: web.Request) -> web.Response:
        player.stop(r.match_info["option"].lower())
        return ok()

    @routes.put("/v1/player/pause/{option}")
    async def pause(r: web.Request) -> web.Response:
        player.pause(r.match_info["option"].lower())
        return ok()

    @routes.put("/v1/player/resume")
    async def resume(_: web.Request) -> web.Response:
        player.resume()
        return ok()

    @routes.put("/v1/player/skipForward")
    async def skip(_: web.Request) -> web.Response:
        player.skip_forward()
        return ok()

    @routes.get("/v1/player/mainSequences")
    async def main_sequences(_: web.Request) -> web.Response:
        return web.json_response(player.main_sequences())

    @routes.put("/v1/player/mainSequences/repeatCurrent")
    async def repeat_current(_: web.Request) -> web.Response:
        player.repeat_current()
        return ok()

    @routes.put("/v1/player/mainSequences/playNext/{id}")
    async def play_next(r: web.Request) -> web.Response:
        player.play_next(r.match_info["id"])
        return ok()

    @routes.post("/v1/player/mainSequences/resetQueue")
    async def reset_queue(r: web.Request) -> web.Response:
        try:
            body = await r.json()
            ids = body["ids"]
            if not isinstance(ids, list):
                raise TypeError
        except (ValueError, KeyError, TypeError) as err:
            raise MockError(400, 'Body must be {"ids": [...]}') from err
        player.reset_queue([str(i) for i in ids])
        return ok()

    @routes.get("/v1/player/overrides")
    async def overrides(_: web.Request) -> web.Response:
        return web.json_response(player.overrides_json())

    @routes.put("/v1/player/overrides/play/{id}")
    async def play_override(r: web.Request) -> web.Response:
        player.play_override(r.match_info["id"])
        return ok()

    @routes.put("/v1/player/trigger/{spec}")
    async def trigger(r: web.Request) -> web.Response:
        player.trigger(r.match_info["spec"])
        return ok()

    @routes.get("/v1/player/cueList")
    async def cue_list(_: web.Request) -> web.Response:
        return web.json_response(player.cue_list())

    @routes.put("/v1/player/cueList/play/{id}")
    async def play_cue(r: web.Request) -> web.Response:
        player.play_cue(r.match_info["id"])
        return ok()

    # ---- mock-only helpers (not part of the real API) --------------------
    @routes.get("/mock")
    async def mock_help(_: web.Request) -> web.Response:
        return web.json_response(
            {
                "mode": player.mode,
                "lastTrigger": player.last_trigger,
                "helpers": [
                    "PUT /mock/mode/{disabled|show|live}",
                    "PUT /mock/startShow/{name}   (on-demand show, no end time)",
                    "PUT /mock/resumeSchedule     (restart a scheduled show you stopped)",
                    "PUT /mock/runShow/{name}/{minutes}  (show with times, from now)",
                    "PUT /mock/endShow",
                ],
            }
        )

    @routes.put("/mock/mode/{mode}")
    async def mock_mode(r: web.Request) -> web.Response:
        player.set_mode(r.match_info["mode"])
        return ok()

    @routes.put("/mock/startShow/{name}")
    async def mock_start(r: web.Request) -> web.Response:
        player.start_on_demand(r.match_info["name"])
        return ok()

    @routes.put("/mock/runShow/{name}/{minutes}")
    async def mock_run_show(r: web.Request) -> web.Response:
        try:
            minutes = float(r.match_info["minutes"])
        except ValueError as err:
            raise MockError(400, "minutes must be a number") from err
        player.run_show(r.match_info["name"], minutes)
        return ok()

    @routes.put("/mock/resumeSchedule")
    async def mock_resume_schedule(_: web.Request) -> web.Response:
        player.resume_schedule()
        return ok()

    @routes.put("/mock/endShow")
    async def mock_end(_: web.Request) -> web.Response:
        player._end_show()
        return ok()

    app = web.Application(middlewares=[simulate])
    app[PLAYER_KEY] = player
    app.add_routes(routes)
    return app


def _make_clock(fake_now: str | None, speed: float) -> Callable[[], datetime]:
    real_start = time.time()
    start = datetime.now().astimezone()
    if fake_now:
        if "T" in fake_now:
            start = datetime.fromisoformat(fake_now).astimezone()
        else:
            hh, mm, *ss = (int(p) for p in fake_now.split(":"))
            start = start.replace(hour=hh, minute=mm, second=ss[0] if ss else 0, microsecond=0)

    def now() -> datetime:
        return start + timedelta(seconds=(time.time() - real_start) * speed)

    return now


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8888)
    parser.add_argument("--mode", choices=["disabled", "show", "live"], default="show")
    parser.add_argument("--fake-now", help="Start the clock at HH:MM[:SS] today, or a full ISO datetime")
    parser.add_argument("--speed", type=float, default=1.0, help="Clock speed multiplier")
    parser.add_argument("--no-schedule", action="store_true", help="Don't auto-start scheduled shows")
    parser.add_argument(
        "--run-show",
        metavar="NAME:MINUTES",
        help='Start with a show running from now, e.g. "Main Show:120" (real-clock demos and screenshots)',
    )
    parser.add_argument(
        "--command-lag",
        type=float,
        default=1.0,
        help="Seconds after a command during which /status still shows the old state (like a real "
        "Control Panel). 0 = instant.",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    player = MockPlayer(
        now_fn=_make_clock(args.fake_now, args.speed),
        mode=args.mode,
        auto_schedule=not args.no_schedule,
        command_lag=args.command_lag,
    )
    if args.run_show:
        name, _, minutes = args.run_show.rpartition(":")
        player.run_show(name or "Main Show", float(minutes or 120))
    web.run_app(create_app(player), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
