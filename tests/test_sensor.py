"""End-to-end: integration polling the mock through a simulated evening."""

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lightorama.const import DOMAIN, SCAN_INTERVAL
from custom_components.lightorama.diagnostics import async_get_config_entry_diagnostics

P = "sensor.light_o_rama_"


async def _setup(hass: HomeAssistant, port: int) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=f"127.0.0.1:{port}", data={CONF_HOST: "127.0.0.1", CONF_PORT: port}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _advance(hass: HomeAssistant, freezer, delta: timedelta) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    # Coordinator polls run as background tasks; wait for them too.
    await hass.async_block_till_done(wait_background_tasks=True)


def _state(hass: HomeAssistant, key: str):
    state = hass.states.get(P + key)
    assert state is not None, f"{P + key} missing"
    return state


async def test_evening(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    entry = await _setup(hass, server.port)
    assert entry.state is ConfigEntryState.LOADED

    # 17:29:50 — between shows.
    assert _state(hass, "player_status").state == "idle"
    assert _state(hass, "player_status").attributes["player_mode"] == "show"
    assert _state(hass, "active_show").state == STATE_UNKNOWN
    assert _state(hass, "current_sequence").state == STATE_UNKNOWN
    assert _state(hass, "next_sequence").state == STATE_UNKNOWN
    assert _state(hass, "active_show_ends").state == STATE_UNKNOWN
    assert _state(hass, "next_scheduled_show").state == "Main Show"
    start = dt_util.parse_datetime(_state(hass, "next_show_starts").state)
    assert start == dt_util.parse_datetime("2026-11-30T17:30:00-05:00")

    # 17:30:05 — Main Show starts on schedule.
    await _advance(hass, freezer, SCAN_INTERVAL * 3)
    assert _state(hass, "player_status").state == "playing"
    assert _state(hass, "active_show").state == "Main Show"
    show_ends = dt_util.parse_datetime(_state(hass, "active_show_ends").state)
    assert show_ends == dt_util.parse_datetime("2026-11-30T21:30:00-05:00")
    current = _state(hass, "current_sequence")
    assert current.state == "01Rockin Around"
    assert current.attributes["media_filename"] == "01Rockin Around.mp3"
    assert current.attributes["duration"] == 123.78
    ends = dt_util.parse_datetime(_state(hass, "current_sequence_ends").state)
    # Timestamp sensor states are whole seconds; the attribute keeps microseconds.
    assert ends == current.attributes["end_time"].replace(microsecond=0)
    nxt = _state(hass, "next_sequence")
    assert nxt.state == "P1offhours"
    assert nxt.attributes["queue_length"] == 23
    assert nxt.attributes["queue"][:2] == ["P1offhours", "02ISawThreeShips"]
    assert nxt.attributes["estimated_start"] == current.attributes["end_time"]
    # Active show isn't "next"; tomorrow's offhours is.
    assert _state(hass, "next_scheduled_show").state == "offhours"

    # Two and a bit minutes later the next song is up.
    await _advance(hass, freezer, timedelta(seconds=125))
    assert _state(hass, "current_sequence").state == "P1offhours"
    assert _state(hass, "next_sequence").state == "02ISawThreeShips"

    # Diagnostics expose the raw response with the host redacted.
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"][CONF_HOST] == "**REDACTED**"
    assert diag["status"]["activeShow"]["name"] == "Main Show"

    # Player switched to disabled in the Control Panel.
    player.set_mode("disabled")
    await _advance(hass, freezer, SCAN_INTERVAL)
    assert _state(hass, "player_status").state == "disabled"
    assert _state(hass, "active_show").state == STATE_UNKNOWN


async def test_paused(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    freezer.tick(timedelta(seconds=15))  # show running before HA connects
    await _setup(hass, server.port)
    player.pause("immediately")
    await _advance(hass, freezer, SCAN_INTERVAL)
    assert _state(hass, "player_status").state == "paused"
    assert _state(hass, "current_sequence_ends").state == STATE_UNKNOWN
    player.resume()
    await _advance(hass, freezer, SCAN_INTERVAL)
    assert _state(hass, "player_status").state == "playing"


async def test_show_pc_goes_away(hass: HomeAssistant, lor_server, freezer) -> None:
    server, _ = lor_server
    await _setup(hass, server.port)
    await server.close()
    await _advance(hass, freezer, SCAN_INTERVAL)
    assert _state(hass, "player_status").state == STATE_UNAVAILABLE
    assert _state(hass, "current_sequence").state == STATE_UNAVAILABLE


async def test_setup_retries_when_unreachable(hass: HomeAssistant, lor_server) -> None:
    server, _ = lor_server
    port = server.port
    await server.close()
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_HOST: "127.0.0.1", CONF_PORT: port})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
