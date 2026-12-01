"""The mock behaves like a real Control Panel (as observed 2026-11-30)."""

from datetime import timedelta

from aiohttp import ClientSession


async def _req(session: ClientSession, method: str, url: str):
    async with session.request(method, url) as resp:
        return resp.status, await resp.read()


async def test_status_codes_and_bodies(lor_server) -> None:
    server, _ = lor_server  # 17:29:50, between shows
    base = f"http://127.0.0.1:{server.port}/v1/player"
    async with ClientSession() as s:
        # Successful command: 200, empty body.
        assert await _req(s, "PUT", f"{base}/volumeLevel/56") == (200, b"")
        # Wrong-mode read: an empty list, not an error.
        status, body = await _req(s, "GET", f"{base}/cueList")
        assert (status, body.strip()) == (200, b"[]")
        # A read that needs a show, without one: 404, empty body.
        assert await _req(s, "GET", f"{base}/mainSequences") == (404, b"")
        # A command that can't be carried out: 400, empty body.
        assert await _req(s, "PUT", f"{base}/cueList/play/00000000-0000-0000-0000-000000000000") == (400, b"")
        # Skip with no show: a harmless 200.
        assert await _req(s, "PUT", f"{base}/skipForward") == (200, b"")


async def test_pause_and_stop_after_song_look_real(lor_server, freezer) -> None:
    _server, player = lor_server
    freezer.tick(timedelta(seconds=15))  # Main Show running
    player.advance()

    player.pause("immediately")
    status = player.status()
    assert (status["playbackState"], status["isPaused"], status["pendingStopOption"]) == (
        "paused",
        True,
        "immediately",
    )
    player.resume()
    assert player.status()["pendingStopOption"] is None

    stopped_at = player.now_fn()
    player.stop("aftersong")
    status = player.status()
    assert status["playbackState"] == "stopping"
    assert status["pendingStopOption"] == "afterSong"
    assert status["activeShow"]["isShuttingDown"] is True
    assert status["upcomingQueue"]["items"] == []
    assert status["activeShow"]["endTime"] == stopped_at.isoformat(timespec="seconds")

    freezer.tick(timedelta(minutes=5))  # the song finishes; the show is over
    player.advance()
    status = player.status()
    assert (status["hasActiveShow"], status["playbackState"], status["pendingStopOption"]) == (
        False,
        "stopped",
        None,
    )
    player.advance()
    assert player.show is None  # a stopped scheduled show stays stopped


async def test_scheduled_end_finishes_the_song(lor_server, freezer) -> None:
    _server, player = lor_server
    freezer.tick(timedelta(seconds=15))
    player.advance()
    # Jump to 21:30:05, just past Main Show's 21:30 end.
    freezer.tick(timedelta(hours=4))
    player.advance()
    if player.show is not None:  # a song is still finishing past the end time
        status = player.status()
        assert status["playbackState"] == "stopping"
        assert status["activeShow"]["isShuttingDown"] is True
        assert status["upcomingQueue"]["items"] == []
    freezer.tick(timedelta(minutes=6))
    player.advance()
    assert player.show is None


async def test_run_show_from_now(lor_server) -> None:
    """Mock-only helper for demos: a show with real start/end times, starting now."""
    _server, player = lor_server
    player.run_show("Main Show", 120)
    status = player.status()
    show = status["activeShow"]
    assert (status["hasActiveShow"], show["name"], show["isOnDemandShow"]) == (True, "Main Show", False)
    assert show["startTime"] == "2026-11-30T17:29:00-05:00"  # rounded down to the minute
    assert show["endTime"] == "2026-11-30T19:29:00-05:00"
    assert status["playbackState"] == "playing"
