"""UI setup: ask for host + port, prove we can read status, then save."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import slugify

from . import dashboard_help
from .api import LorApiError, LorClient, LorConnectionError
from .const import (
    CONF_PIN,
    CONF_RELOCK_SECONDS,
    DEFAULT_NAME,
    DEFAULT_RELOCK_SECONDS,
    DOMAIN,
    MAX_RELOCK_SECONDS,
    MIN_RELOCK_SECONDS,
)

_LOGGER = logging.getLogger(__name__)

_CONNECTION_FIELDS = {
    vol.Required(CONF_HOST): str,
    # No default: the REST port is whatever you chose in Control Panel
    # Settings > Integration.
    vol.Required(CONF_PORT): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
}
STEP_USER_SCHEMA = vol.Schema(
    {
        # A "Display" is everything one Control Panel runs (not an LOR "show").
        # It names the device, so entity IDs follow it: "Front Yard" ->
        # sensor.front_yard_player_status. Prefilled so one-display setups
        # keep the familiar light_o_rama_* IDs.
        vol.Required(CONF_NAME, default=DEFAULT_NAME): str,
        **_CONNECTION_FIELDS,
        # Optional, so a live display can be protected from the start. Saved
        # to the entry's options, where Configure can change it later.
        vol.Optional(CONF_PIN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
)


def _valid_pin(pin: str) -> bool:
    """Blank (no PIN) or 4-10 digits."""
    return not pin or (pin.isdigit() and 4 <= len(pin) <= 10)


# Renaming a display later is done with HA's own device rename.
RECONFIGURE_SCHEMA = vol.Schema(_CONNECTION_FIELDS)


class LorConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow for Light-O-Rama."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LorOptionsFlow:
        return LorOptionsFlow()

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

    def _name_in_use(self, name: str) -> bool:
        """Another display already has this name (compared as entity-ID slugs)."""
        wanted = slugify(name)
        return any(
            slugify(entry.data.get(CONF_NAME, DEFAULT_NAME)) == wanted
            for entry in self._async_current_entries(include_ignore=False)
        )

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            pin = str(user_input.get(CONF_PIN) or "").strip()
            # The API exposes no serial number, so host:port is our identity.
            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()
            # slugify() would turn a name with no letters/digits into "unknown".
            if not any(ch.isalnum() for ch in name):
                errors[CONF_NAME] = "name_required"
            elif self._name_in_use(name):
                errors[CONF_NAME] = "name_in_use"
            elif not _valid_pin(pin):
                errors[CONF_PIN] = "invalid_pin"
            elif (error := await self._validate(host, port)) is not None:
                errors["base"] = error
            else:
                # Tell them about the dashboard now: the success message shows
                # the steps, and a notification keeps them for later.
                dashboard_help.async_notify(self.hass, name)
                return self.async_create_entry(
                    title=name,
                    data={CONF_NAME: name, CONF_HOST: host, CONF_PORT: port},
                    options={CONF_PIN: pin, CONF_RELOCK_SECONDS: DEFAULT_RELOCK_SECONDS},
                    description_placeholders={"name": name, "steps": dashboard_help.dashboard_steps(name)},
                )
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
                    data_updates={CONF_HOST: host, CONF_PORT: port},
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(RECONFIGURE_SCHEMA, user_input or entry.data),
            errors=errors,
        )


OPTIONS_SCHEMA = vol.Schema(
    {
        # Blank = unlocking is a single tap. Masked in the UI.
        vol.Optional(CONF_PIN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
        vol.Required(CONF_RELOCK_SECONDS, default=DEFAULT_RELOCK_SECONDS): NumberSelector(
            NumberSelectorConfig(
                min=MIN_RELOCK_SECONDS,
                max=MAX_RELOCK_SECONDS,
                step=1,
                unit_of_measurement="s",
                mode=NumberSelectorMode.BOX,
            )
        ),
    }
)


class LorOptionsFlow(OptionsFlow):
    """Configure → show-control PIN and auto-relock time."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = str(user_input.get(CONF_PIN) or "").strip()
            if not _valid_pin(pin):
                errors[CONF_PIN] = "invalid_pin"
            else:
                # Saving reloads the entry (see __init__.py), which re-locks controls.
                return self.async_create_entry(
                    data={CONF_PIN: pin, CONF_RELOCK_SECONDS: int(user_input[CONF_RELOCK_SECONDS])}
                )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, user_input or self.config_entry.options
            ),
            errors=errors,
        )
