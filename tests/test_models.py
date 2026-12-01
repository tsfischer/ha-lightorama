"""Parsing tests against real Control Panel responses (no HA needed)."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.lightorama.models import (
    LorStatus,
    PlayerStatus,
    parse_datetime,
    parse_timespan,
)

from .conftest import load_fixture

EST = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("00:00:00", timedelta(0)),
        ("00:01:42", timedelta(minutes=1, seconds=42)),
        ("00:02:03.7800000", timedelta(minutes=2, seconds=3, milliseconds=780)),
        ("01:00:06.2900000", timedelta(hours=1, seconds=6, milliseconds=290)),
        ("1.02:03:04", timedelta(days=1, hours=2, minutes=3, seconds=4)),
        ("garbage", None),
        (None, None),
    ],
)
def test_parse_timespan(raw, expected) -> None:
    assert parse_timespan(raw) == expected


def test_parse_datetime_seven_digit_fraction() -> None:
    dt = parse_datetime("2026-11-30T15:18:11.3732716-05:00")
    assert dt == datetime(2026, 11, 30, 15, 18, 11, 373271, tzinfo=dt.tzinfo)
    assert dt.utcoffset() == timedelta(hours=-5)
    assert parse_datetime(None) is None
    assert parse_datetime("2026-11-30T15:18:11") is None  # naive → rejected


def test_idle_status() -> None:
    status = LorStatus.from_api(load_fixture("status_idle.json"))
    assert status.player_status is PlayerStatus.IDLE
    assert status.active_show is None  # "No Show" placeholder ignored
    assert status.current_sequence is None
    assert status.next_sequence is None
    # Before 07:00 the first entry is next...
    nxt = status.next_scheduled_show(datetime(2026, 11, 30, 6, 0, tzinfo=EST))
    assert nxt.name == "offhours"
    # ...after it has started, skip it.
    nxt = status.next_scheduled_show(datetime(2026, 11, 30, 8, 0, tzinfo=EST))
    assert nxt.name == "Main Show"
    assert nxt.start_time == datetime(2026, 11, 30, 17, 25, tzinfo=EST)


def test_playing_status() -> None:
    status = LorStatus.from_api(load_fixture("status_playing.json"))
    assert status.player_status is PlayerStatus.PLAYING
    assert status.active_show.name == "offhours"
    current = status.current_sequence
    assert current.name == "01Rockin Around"
    assert current.media_filename == "01Rockin Around.mp3"
    assert status.current_sequence_end == parse_datetime("2026-11-30T15:18:11.3732716-05:00") + timedelta(
        seconds=123.78
    )
    assert status.next_sequence.name == "P1offhours"
    assert status.next_sequence.start_time is None  # meaningless upstream value dropped
    assert status.upcoming_duration == timedelta(hours=1, seconds=6.29)
    now = datetime(2026, 11, 30, 15, 20, tzinfo=EST)
    assert status.next_scheduled_show(now).name == "Main Show"


def test_equality_ignores_per_poll_noise() -> None:
    """Two polls a second apart parse equal unless something real changed."""
    a = load_fixture("status_playing.json")
    b = load_fixture("status_playing.json")
    b["playingQueue"]["items"][0]["playedDuration"] = "00:01:25.1232635"
    b["playingQueue"]["items"][0]["remainingDuration"] = "00:00:38.6567365"
    for item in b["upcomingQueue"]["items"]:
        item["startTime"] = "2026-11-30T15:19:36.6729106-05:00"
    assert LorStatus.from_api(a) == LorStatus.from_api(b)


@pytest.mark.parametrize(
    ("changes", "show_changes", "expected"),
    [
        ({"playerMode": "disabled"}, {}, PlayerStatus.DISABLED),
        ({"isPaused": True, "playbackState": "paused"}, {}, PlayerStatus.PAUSED),
        ({}, {"isShuttingDown": True}, PlayerStatus.SHUTTING_DOWN),
        ({"playbackState": "stopped"}, {"isWaitingForStartTrigger": True}, PlayerStatus.WAITING_FOR_TRIGGER),
        ({"playbackState": "stopped"}, {"isInitialized": False}, PlayerStatus.STARTING),
        ({"playbackState": "stopped"}, {}, PlayerStatus.IDLE),
    ],
)
def test_player_status_mapping(changes, show_changes, expected) -> None:
    data = load_fixture("status_playing.json")
    data.update(changes)
    data["activeShow"].update(show_changes)
    assert LorStatus.from_api(data).player_status is expected


def test_paused_has_no_end_time() -> None:
    data = load_fixture("status_playing.json")
    data["isPaused"] = True
    assert LorStatus.from_api(data).current_sequence_end is None


def test_real_on_demand_show() -> None:
    """Captured from a real Control Panel: an on-demand show has no times."""
    status = LorStatus.from_api(load_fixture("status_on_demand.json"))
    assert status.player_status is PlayerStatus.PLAYING
    assert status.on_demand_show_active is True
    show = status.active_show
    assert show.name == "offhours"
    assert show.is_on_demand is True
    assert (show.start_time, show.end_time) == (None, None)
    assert status.current_sequence.name == "01Rockin Around"
    assert status.next_sequence.name == "P1offhours"
    # Scheduled shows are still listed during an on-demand show.
    assert status.next_scheduled_show(datetime(2026, 11, 30, 22, 7, tzinfo=EST)).name == "offhours"


def test_real_paused() -> None:
    """Captured from a real Control Panel after "Pause now"."""
    status = LorStatus.from_api(load_fixture("status_paused.json"))
    assert status.player_status is PlayerStatus.PAUSED
    assert status.pending_stop_option == "immediately"  # pausing sets it too
    assert status.current_sequence.name == "P1offhours"
    assert status.current_sequence_end is None  # no end time while paused


def test_real_stopping_after_song() -> None:
    """Captured from a real Control Panel after "Stop after song"."""
    status = LorStatus.from_api(load_fixture("status_stopping.json"))
    assert status.playback_state == "stopping"
    assert status.player_status is PlayerStatus.SHUTTING_DOWN
    assert status.pending_stop_option == "afterSong"
    assert status.next_sequence is None  # the upcoming queue is emptied
    # endTime is when the stop was requested; the song may run past it.
    assert status.active_show.end_time == parse_datetime("2026-11-30T22:09:40.4869588-05:00")
    assert status.current_sequence.name == "02ISawThreeShips"
