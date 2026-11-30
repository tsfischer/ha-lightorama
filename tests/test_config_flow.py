"""Config flow (the 'Add integration' dialog)."""

import socket
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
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
    assert result["title"] == "Light-O-Rama (127.0.0.1)"
    assert result["data"] == {CONF_HOST: "127.0.0.1", CONF_PORT: server.port}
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
