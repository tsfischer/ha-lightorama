"""Config flow (the 'Add integration' dialog)."""

import socket
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lightorama.const import DOMAIN


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _skip_setup():
    # Flow tests only test the flow; don't actually set the entry up.
    return patch("custom_components.lightorama.async_setup_entry", return_value=True)


async def test_user_flow_success(hass: HomeAssistant, lor_server) -> None:
    server, _ = lor_server
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    with _skip_setup():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Display name left at its prefilled default.
    assert result["title"] == "Light-O-Rama"
    assert result["data"] == {CONF_NAME: "Light-O-Rama", CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
    assert result["result"].unique_id == f"127.0.0.1:{server.port}"


async def test_cannot_connect_then_recover(hass: HomeAssistant, lor_server) -> None:
    server, _ = lor_server
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: _free_port()}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    with _skip_setup():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_invalid_response(hass: HomeAssistant, socket_enabled) -> None:
    async def not_lor(_: web.Request) -> web.Response:
        return web.json_response({"hello": "world"})

    app = web.Application()
    app.router.add_get("/v1/player/status", not_lor)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    try:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
        )
    finally:
        await server.close()
    assert result["errors"] == {"base": "invalid_response"}


async def test_already_configured(hass: HomeAssistant, lor_server) -> None:
    server, _ = lor_server
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"127.0.0.1:{server.port}",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: server.port},
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_display_name(hass: HomeAssistant, lor_server) -> None:
    server, _ = lor_server
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with _skip_setup():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_NAME: "  Front Yard ", CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
        )
    assert result["title"] == "Front Yard"
    assert result["data"][CONF_NAME] == "Front Yard"


async def test_display_name_must_be_unique_and_present(hass: HomeAssistant, lor_server) -> None:
    server, _ = lor_server
    # An existing display (different Control Panel) already called "Front Yard".
    MockConfigEntry(
        domain=DOMAIN,
        unique_id="10.0.0.9:1234",
        title="Front Yard",
        data={CONF_NAME: "Front Yard", CONF_HOST: "10.0.0.9", CONF_PORT: 1234},
    ).add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    # Same name in a different form ("front-yard" → front_yard) still clashes.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "front-yard", CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
    )
    assert result["errors"] == {CONF_NAME: "name_in_use"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: " !! ", CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
    )
    assert result["errors"] == {CONF_NAME: "name_required"}
    with _skip_setup():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_NAME: "Church", CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_entry_without_name_keeps_default_device_name(hass: HomeAssistant, lor_server) -> None:
    """Entries created before display names existed keep light_o_rama_* IDs."""
    server, _ = lor_server
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"127.0.0.1:{server.port}",
        data={CONF_HOST: "127.0.0.1", CONF_PORT: server.port},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.light_o_rama_player_status") is not None


async def test_pin_at_setup(hass: HomeAssistant, lor_server) -> None:
    """A PIN entered when adding the display protects it from the start."""
    from custom_components.lightorama.const import CONF_PIN, CONF_RELOCK_SECONDS, DEFAULT_RELOCK_SECONDS

    server, _ = lor_server
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Front Yard", CONF_HOST: "127.0.0.1", CONF_PORT: server.port, CONF_PIN: "12"},
    )
    assert result["errors"] == {CONF_PIN: "invalid_pin"}

    # Not skipping setup this time: check the lock really requires the PIN.
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_NAME: "Front Yard", CONF_HOST: "127.0.0.1", CONF_PORT: server.port, CONF_PIN: "8642"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.options == {CONF_PIN: "8642", CONF_RELOCK_SECONDS: DEFAULT_RELOCK_SECONDS}
    await hass.async_block_till_done()
    lock = hass.states.get("lock.front_yard_show_controls")
    assert lock.attributes["pin_required"] is True


async def test_no_pin_at_setup(hass: HomeAssistant, lor_server) -> None:
    from custom_components.lightorama.const import CONF_PIN

    server, _ = lor_server
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    with _skip_setup():
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
        )
    assert result["result"].options[CONF_PIN] == ""  # tap to unlock


def _notifications(hass: HomeAssistant) -> dict:
    from homeassistant.components.persistent_notification import _async_get_or_create_notifications

    return _async_get_or_create_notifications(hass)


async def _add_display(hass: HomeAssistant, port: int, name: str):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: name, CONF_HOST: "127.0.0.1", CONF_PORT: port}
    )
    await hass.async_block_till_done()
    return result


async def test_dashboard_help_on_add(hass: HomeAssistant, lor_server) -> None:
    """Adding a display explains the dashboard: in the success message and one notification."""
    server, _ = lor_server
    result = await _add_display(hass, server.port, "Front Yard")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    placeholders = result["description_placeholders"]
    assert placeholders["name"] == "Front Yard"
    assert "type: custom:lightorama" in placeholders["steps"]
    assert "display: Front Yard" in placeholders["steps"]

    note = _notifications(hass)["lightorama_dashboard_front_yard"]
    assert note["title"] == "Add a dashboard for Front Yard"
    assert "display: Front Yard" in note["message"]

    # Deleting the display removes its notification...
    entry = result["result"]
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert "lightorama_dashboard_front_yard" not in _notifications(hass)

    # ...and adding it again gives one fresh notification.
    await _add_display(hass, server.port, "Front Yard")
    assert [k for k in _notifications(hass) if k.startswith("lightorama_dashboard_")] == [
        "lightorama_dashboard_front_yard"
    ]


async def test_no_dashboard_notification_on_restart(hass: HomeAssistant, lor_server) -> None:
    """Setting up an existing display (as on every HA restart) doesn't nag."""
    server, _ = lor_server
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"127.0.0.1:{server.port}",
        data={CONF_NAME: "Front Yard", CONF_HOST: "127.0.0.1", CONF_PORT: server.port},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert not [k for k in _notifications(hass) if k.startswith("lightorama_dashboard_")]
