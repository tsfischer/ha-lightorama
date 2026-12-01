"""Show controls: locked by default, PIN, auto-relock, and every command."""

from datetime import timedelta

import pytest
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lightorama.const import CONF_PIN, CONF_RELOCK_SECONDS, DOMAIN
from custom_components.lightorama.diagnostics import async_get_config_entry_diagnostics

LOCK = "lock.light_o_rama_show_controls"


async def _setup(hass: HomeAssistant, server, freezer, options: dict | None = None) -> MockConfigEntry:
    freezer.tick(timedelta(seconds=15))  # 17:30:05 — Main Show is running
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"127.0.0.1:{server.port}",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: server.port},
        options=options or {},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _call(hass: HomeAssistant, domain: str, service: str, data: dict) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _unlock(hass: HomeAssistant, code: str | None = None) -> None:
    data = {"entity_id": LOCK} | ({"code": code} if code else {})
    await _call(hass, "lock", "unlock", data)


async def _tick(hass: HomeAssistant, freezer, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_locked_by_default_refuses_everything(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    await _setup(hass, server, freezer)
    assert hass.states.get(LOCK).state == "locked"

    attempts = [
        ("button", "press", {"entity_id": "button.light_o_rama_stop_now"}),
        ("button", "press", {"entity_id": "button.light_o_rama_skip_forward"}),
        ("number", "set_value", {"entity_id": "number.light_o_rama_volume", "value": 10}),
        ("number", "set_value", {"entity_id": "number.light_o_rama_master_dimmer", "value": 0}),
        ("switch", "turn_on", {"entity_id": "switch.light_o_rama_mute"}),
        ("select", "select_option", {"entity_id": "select.light_o_rama_play_next", "option": "04Frosty"}),
        (DOMAIN, "play_override", {"override": "All Lights Off"}),
        (DOMAIN, "fire_trigger", {"network": 0, "unit": "0A", "circuit": 1}),
        (DOMAIN, "set_queue", {"sequences": ["04Frosty"]}),
    ]
    for domain, service, data in attempts:
        with pytest.raises(ServiceValidationError) as err:
            await _call(hass, domain, service, data)
        assert err.value.translation_key == "controls_locked", (domain, service)

    # Nothing reached the show.
    assert player.show is not None and player.show.name == "Main Show"
    assert player.current.seq.name == "01Rockin Around"
    assert (player.volume, player.dimming, player.muted) == (56, 100, False)
    assert player.last_trigger is None


async def test_unlocked_commands_reach_the_show(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    await _setup(hass, server, freezer)
    await _unlock(hass)
    lock = hass.states.get(LOCK)
    assert lock.state == "unlocked"
    assert lock.attributes["pin_required"] is False

    # Play next: the select shows the upcoming song and can change it.
    select = hass.states.get("select.light_o_rama_play_next")
    assert select.state == "P1offhours"
    assert "04Frosty" in select.attributes["options"]
    await _call(hass, "select", "select_option", {"entity_id": select.entity_id, "option": "04Frosty"})
    assert player.upcoming[0].seq.name == "04Frosty"
    assert hass.states.get("select.light_o_rama_play_next").state == "04Frosty"
    assert hass.states.get("sensor.light_o_rama_next_sequence").state == "04Frosty"

    await _call(hass, "number", "set_value", {"entity_id": "number.light_o_rama_volume", "value": 30})
    await _call(hass, "number", "set_value", {"entity_id": "number.light_o_rama_master_dimmer", "value": 75})
    await _call(hass, "switch", "turn_on", {"entity_id": "switch.light_o_rama_mute"})
    assert (player.volume, player.dimming, player.muted) == (30, 75, True)
    assert hass.states.get("number.light_o_rama_volume").state == "30"
    assert hass.states.get("switch.light_o_rama_mute").state == "on"

    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_skip_forward"})
    assert player.current.seq.name == "04Frosty"

    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_pause_now"})
    assert hass.states.get("sensor.light_o_rama_player_status").state == "paused"
    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_resume"})
    assert hass.states.get("sensor.light_o_rama_player_status").state == "playing"

    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_stop_after_song"})
    assert player.pending_stop == "aftersong"
    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_stop_now"})
    assert player.show is None
    assert hass.states.get("sensor.light_o_rama_active_show").state == "unknown"
    # No show → queue controls go unavailable.
    assert hass.states.get("select.light_o_rama_play_next").state == "unavailable"
    assert hass.states.get("button.light_o_rama_repeat_current_song").state == "unavailable"


async def test_relocks_after_window(hass: HomeAssistant, lor_server, freezer) -> None:
    server, _ = lor_server
    await _setup(hass, server, freezer, {CONF_PIN: "", CONF_RELOCK_SECONDS: 120})
    await _unlock(hass)
    await _tick(hass, freezer, 60)
    # Using a control doesn't extend the window.
    await _call(hass, "number", "set_value", {"entity_id": "number.light_o_rama_volume", "value": 40})
    await _tick(hass, freezer, 59)
    assert hass.states.get(LOCK).state == "unlocked"
    await _tick(hass, freezer, 2)
    assert hass.states.get(LOCK).state == "locked"
    with pytest.raises(ServiceValidationError):
        await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_skip_forward"})


async def test_manual_lock(hass: HomeAssistant, lor_server, freezer) -> None:
    server, _ = lor_server
    await _setup(hass, server, freezer)
    await _unlock(hass)
    await _call(hass, "lock", "lock", {"entity_id": LOCK})
    assert hass.states.get(LOCK).state == "locked"


async def test_pin(hass: HomeAssistant, lor_server, freezer) -> None:
    server, _ = lor_server
    entry = await _setup(hass, server, freezer, {CONF_PIN: "2468", CONF_RELOCK_SECONDS: 120})
    state = hass.states.get(LOCK)
    assert state.attributes["pin_required"] is True
    assert state.attributes["code_format"] == r"^\d+$"

    with pytest.raises(ServiceValidationError):
        await _unlock(hass)  # no code
    with pytest.raises(ServiceValidationError) as err:
        await _unlock(hass, "1357")
    assert err.value.translation_key == "wrong_pin"
    assert hass.states.get(LOCK).state == "locked"

    await _unlock(hass, "2468")
    assert hass.states.get(LOCK).state == "unlocked"

    # With a PIN, HA asks for a code when locking too, so it must be the right one.
    with pytest.raises(ServiceValidationError):
        await _call(hass, "lock", "lock", {"entity_id": LOCK})  # no code
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, "lock", "lock", {"entity_id": LOCK, "code": "1357"})
    assert err.value.translation_key == "wrong_pin"
    assert hass.states.get(LOCK).state == "unlocked"
    await _call(hass, "lock", "lock", {"entity_id": LOCK, "code": "2468"})
    assert hass.states.get(LOCK).state == "locked"

    # Automatic re-locking needs no code.
    await _unlock(hass, "2468")
    await _tick(hass, freezer, 121)
    assert hass.states.get(LOCK).state == "locked"

    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["options"][CONF_PIN] == "**REDACTED**"
    assert diag["controls_unlocked"] is False  # re-locked above


async def test_options_flow_sets_pin_and_relocks(hass: HomeAssistant, lor_server, freezer) -> None:
    server, _ = lor_server
    entry = await _setup(hass, server, freezer)
    await _unlock(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_PIN: "12", CONF_RELOCK_SECONDS: 60}
    )
    assert result["errors"] == {CONF_PIN: "invalid_pin"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_PIN: "4321", CONF_RELOCK_SECONDS: 60}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options == {CONF_PIN: "4321", CONF_RELOCK_SECONDS: 60}
    # Reloaded with the new settings, and locked again.
    lock = hass.states.get(LOCK)
    assert lock.state == "locked"
    assert lock.attributes["pin_required"] is True
    assert lock.attributes["relock_after_seconds"] == 60

    # Clearing the PIN goes back to tap-to-unlock.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_PIN: "", CONF_RELOCK_SECONDS: 60}
    )
    await hass.async_block_till_done()
    await _unlock(hass)
    assert hass.states.get(LOCK).state == "unlocked"


async def test_actions(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    await _setup(hass, server, freezer)
    await _unlock(hass)

    await _call(hass, DOMAIN, "play_override", {"override": "all lights off"})  # case-insensitive
    assert player.current.source == "override"
    assert hass.states.get("sensor.light_o_rama_current_sequence").state == "All Lights Off"

    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, DOMAIN, "play_override", {"override": "Nope"})
    assert err.value.translation_key == "override_not_found"
    assert "Radio Station Reminder" in err.value.translation_placeholders["available"]

    await _call(hass, DOMAIN, "fire_trigger", {"network": "AuxA", "unit": "a", "circuit": 12})
    assert player.last_trigger == "AuxA-0A-12"
    await _call(hass, DOMAIN, "fire_trigger", {"network": 0, "unit": "F0", "circuit": 512})
    assert player.last_trigger == "0-F0-512"

    await _call(hass, DOMAIN, "set_queue", {"sequences": ["04Frosty", "06FelizNavidad"]})
    assert [e.seq.name for e in player.upcoming] == ["04Frosty", "06FelizNavidad"]
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, DOMAIN, "set_queue", {"sequences": ["04Frosty", "Not A Song"]})
    assert err.value.translation_key == "unknown_sequence"
    assert [e.seq.name for e in player.upcoming] == ["04Frosty", "06FelizNavidad"]  # unchanged


@pytest.mark.parametrize(
    "data",
    [
        {"network": 16, "unit": "0A", "circuit": 1},
        {"network": "AuxZ", "unit": "0A", "circuit": 1},
        {"network": 0, "unit": "F1", "circuit": 1},
        {"network": 0, "unit": "zz", "circuit": 1},
        {"network": 0, "unit": "0A", "circuit": 513},
    ],
)
async def test_trigger_validation(hass: HomeAssistant, lor_server, freezer, data) -> None:
    import voluptuous as vol

    server, player = lor_server
    await _setup(hass, server, freezer)
    await _unlock(hass)
    with pytest.raises(vol.Invalid):
        await _call(hass, DOMAIN, "fire_trigger", data)
    assert player.last_trigger is None


async def test_play_cue_in_live_mode(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    player.set_mode("live")
    await _setup(hass, server, freezer)
    await _unlock(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, DOMAIN, "play_cue", {"cue": "Retired Cue"})  # inactive
    assert err.value.translation_key == "cue_not_found"
    await _call(hass, DOMAIN, "play_cue", {"cue": "Candy Cane Chase"})
    assert player.current.seq.name == "Candy Cane Chase"
    assert hass.states.get("sensor.light_o_rama_current_sequence").state == "Candy Cane Chase"
    # Show-only controls are unavailable in live mode.
    assert hass.states.get("select.light_o_rama_play_next").state == "unavailable"


async def test_resume_only_while_paused(hass: HomeAssistant, lor_server, freezer) -> None:
    server, player = lor_server
    await _setup(hass, server, freezer)
    await _unlock(hass)
    resume = "button.light_o_rama_resume"
    assert hass.states.get(resume).state == "unavailable"  # playing → greyed out

    # Even bypassing the UI (e.g. an automation), pressing it while playing is refused,
    # and a pending "pause after song" is left alone.
    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_pause_after_song"})
    assert player.pending_pause is True
    entity = hass.data["entity_components"]["button"].get_entity(resume)
    with pytest.raises(ServiceValidationError) as err:
        await entity.async_press()
    assert err.value.translation_key == "not_available_now"
    assert player.pending_pause is True

    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_pause_now"})
    assert hass.states.get(resume).state != "unavailable"
    await _call(hass, "button", "press", {"entity_id": resume})
    assert hass.states.get("sensor.light_o_rama_player_status").state == "playing"
    assert hass.states.get(resume).state == "unavailable"


async def test_mock_resume_schedule_restarts_stopped_show(hass: HomeAssistant, lor_server, freezer) -> None:
    """Mock-only helper: a stopped scheduled show stays stopped until resumed."""
    server, player = lor_server
    await _setup(hass, server, freezer)
    await _unlock(hass)
    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_stop_now"})
    await _tick(hass, freezer, 30)
    assert player.show is None  # not restarted by the schedule

    player.resume_schedule()
    assert player.show is not None and player.show.name == "Main Show"
    assert player.show.end is not None  # a scheduled run, not on-demand
    await _tick(hass, freezer, 5)
    assert hass.states.get("sensor.light_o_rama_active_show").state == "Main Show"


async def test_ui_catches_up_when_control_panel_lags(hass: HomeAssistant, lor_server, freezer) -> None:
    """Real Control Panels apply commands a beat late; follow-up refreshes catch it."""
    server, player = lor_server
    player.command_lag = 1.5
    await _setup(hass, server, freezer)
    await _unlock(hass)
    status = "sensor.light_o_rama_player_status"

    await _call(hass, "button", "press", {"entity_id": "button.light_o_rama_pause_now"})
    assert player.paused  # the show did pause...
    assert hass.states.get(status).state == "playing"  # ...but the immediate re-read was stale

    await _tick(hass, freezer, 1)  # follow-up at 1 s: still inside the lag
    assert hass.states.get(status).state == "playing"
    await _tick(hass, freezer, 1)  # follow-up at 2 s: caught up, well before the 5 s poll
    assert hass.states.get(status).state == "paused"
    assert hass.states.get("button.light_o_rama_resume").state != "unavailable"


async def test_plain_language_errors(hass: HomeAssistant, lor_server) -> None:
    """The API gives only a status code; users get a sentence, not "HTTP 404"."""
    from homeassistant.exceptions import HomeAssistantError

    server, _ = lor_server  # 17:29:50: between shows
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"127.0.0.1:{server.port}",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: server.port},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await _unlock(hass)

    # No show running: the Control Panel answers 404 for the song list.
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, DOMAIN, "set_queue", {"sequences": ["04Frosty"]})
    assert err.value.translation_key == "command_not_possible"

    # Show PC unreachable.
    await server.close()
    with pytest.raises(HomeAssistantError) as err:
        await _call(hass, "number", "set_value", {"entity_id": "number.light_o_rama_volume", "value": 30})
    assert err.value.translation_key == "cannot_reach"
