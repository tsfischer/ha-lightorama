"""UI setup: ask for host + port, prove we can read status, then save."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import LorApiError, LorClient, LorConnectionError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

STEP_USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): str,
        # No default: the REST port is whatever you chose in Control Panel
        # Settings > Integration.
        vol.Required(CONF_PORT): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
    }
)


class LorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow for Light-O-Rama."""

    VERSION = 1

    async def _validate(self, host: str, port: int) -> str | None:
        """Return an error key, or None if the Control Panel answered."""
        client = LorClient(async_get_clientsession(self.hass), host, port)
        try:
            await client.get_status()
        except LorConnectionError:
            return "cannot_connect"
        except LorApiError:
            return "invalid_response"
        except Exception:
            _LOGGER.exception("Unexpected error validating Control Panel")
            return "unknown"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            # The API exposes no serial number, so host:port is our identity.
            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()
            if (error := await self._validate(host, port)) is None:
                return self.async_create_entry(
                    title=f"Light-O-Rama ({host})",
                    data={CONF_HOST: host, CONF_PORT: port},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change host/port later (e.g. the show PC got a new IP)."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            await self.async_set_unique_id(f"{host}:{port}")
            if self.unique_id != entry.unique_id:
                # Don't let two entries point at the same Control Panel.
                self._abort_if_unique_id_configured()
            if (error := await self._validate(host, port)) is None:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=f"{host}:{port}",
                    title=f"Light-O-Rama ({host})",
                    data_updates={CONF_HOST: host, CONF_PORT: port},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(STEP_USER_SCHEMA, user_input or entry.data),
            errors=errors,
        )
