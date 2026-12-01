"""The show-control lock ("gate") that every command must pass through.

Why this exists: a show usually has live viewers, so nothing should change it
because of a stray tap. Every command — button, slider, select, switch, or
action, from any dashboard, the device page, voice, or an automation — calls
``async_run_command``, which refuses unless the gate is unlocked.

Unlocking is a separate, deliberate step (the "Show controls" lock entity),
optionally protected by a PIN, and it re-locks itself after a fixed time.
Each unlock opens one window; commands don't extend it.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .api import LorApiError, LorConnectionError
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import LorCoordinator

_LOGGER = logging.getLogger(__name__)


class ControlGate:
    """Locked by default; unlock opens a fixed window, then it locks again."""

    def __init__(self, hass: HomeAssistant, *, pin: str | None, relock_after: timedelta) -> None:
        self._hass = hass
        self.pin = pin or None
        self.relock_after = relock_after
        self.unlocked_until: datetime | None = None
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._listeners: list[CALLBACK_TYPE] = []

    @property
    def requires_pin(self) -> bool:
        return self.pin is not None

    @property
    def is_unlocked(self) -> bool:
        return self.unlocked_until is not None and dt_util.utcnow() < self.unlocked_until

    @callback
    def check_pin(self, code: str | None) -> None:
        """Raise unless the PIN is right (or none is set)."""
        if self.pin is not None and not hmac.compare_digest((code or "").encode(), self.pin.encode()):
            _LOGGER.warning("Show controls: wrong PIN entered")
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="wrong_pin")

    @callback
    def unlock(self, code: str | None) -> None:
        self.check_pin(code)
        self._stop_timer()
        self.unlocked_until = dt_util.utcnow() + self.relock_after
        self._cancel_timer = async_call_later(self._hass, self.relock_after, self._auto_relock)
        _LOGGER.info("Show controls unlocked until %s", self.unlocked_until)
        self._notify()

    @callback
    def lock(self) -> None:
        self._stop_timer()
        if self.unlocked_until is not None:
            _LOGGER.info("Show controls locked")
        self.unlocked_until = None
        self._notify()

    @callback
    def _auto_relock(self, _now: datetime) -> None:
        self._cancel_timer = None
        self.lock()

    def require_unlocked(self) -> None:
        if not self.is_unlocked:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="controls_locked")

    @callback
    def add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def shutdown(self) -> None:
        self._stop_timer()

    def _stop_timer(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()


def command_error(err: LorApiError) -> HomeAssistantError:
    """A plain-language error for a failed request (the API gives no details)."""
    if isinstance(err, LorConnectionError):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="cannot_reach")
    if err.status in (400, 404):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="command_not_possible")
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="command_failed",
        translation_placeholders={"error": str(err)},
    )


async def async_run_command(
    coordinator: LorCoordinator,
    command: Callable[[], Awaitable[None]],
) -> None:
    """Check the lock, send one command, then refresh so the UI catches up."""
    coordinator.gate.require_unlocked()
    try:
        await command()
    except LorApiError as err:
        raise command_error(err) from err
    # Refresh immediately (not the debounced async_request_refresh, which
    # holds back a second refresh for 10 s and makes sliders appear to snap back).
    await coordinator.async_refresh()
    coordinator.async_schedule_follow_up_refreshes()
