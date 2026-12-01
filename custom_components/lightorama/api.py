"""Minimal async client for the Light-O-Rama Control Panel REST API (v1).

Kept free of Home Assistant imports so it can be reused or tested on its own.
This layer does no safety checks: the show-control lock is enforced by the
integration (controls.py) before any command method here is called.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Literal

import aiohttp
from yarl import URL

from .const import REQUEST_TIMEOUT

_LOGGER = logging.getLogger(__name__)

type StopOption = Literal["immediately", "aftersong"]


class LorApiError(Exception):
    """The Control Panel answered, but not with what we expected.

    status is the HTTP status when the Control Panel refused a request. The
    real API answers 400 for a command it can't carry out and 404 for a read
    that needs a running show, always with an empty body.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class LorConnectionError(LorApiError):
    """The Control Panel could not be reached."""


class LorClient:
    """Talks to one Control Panel's REST API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        timeout: float = REQUEST_TIMEOUT,
    ) -> None:
        self._session = session
        self._timeout = timeout
        # yarl handles IPv6 literals and hostnames correctly.
        self._base = URL.build(scheme="http", host=host, port=port, path="/v1/player")

    async def _request(self, method: str, path: str, *, body: Any = None, want_json: bool = True) -> Any:
        url = self._base / path
        if method != "GET":
            # Commands are rare; log them so they can be lined up with status polls.
            _LOGGER.debug("Command: %s %s %s", method, path, body if body is not None else "")
        try:
            async with asyncio.timeout(self._timeout):
                async with self._session.request(method, url, json=body) as resp:
                    if resp.status >= 400:
                        text = await resp.text()
                        raise LorApiError(
                            f"HTTP {resp.status} from {method} {path}: {text[:200]}".rstrip(": "),
                            status=resp.status,
                        )
                    if not want_json:
                        # Replies to commands are undocumented; ignore the body.
                        return None
                    # content_type=None: don't insist on an application/json header.
                    return await resp.json(content_type=None)
        except TimeoutError as err:
            raise LorConnectionError(f"Timed out talking to {url}") from err
        except aiohttp.ClientResponseError as err:
            raise LorApiError(f"Bad response from {url}: {err}") from err
        except aiohttp.ClientError as err:
            raise LorConnectionError(f"Cannot connect to {url}: {err}") from err
        except ValueError as err:  # invalid JSON
            raise LorApiError(f"Invalid JSON from {url}") from err

    async def _get_list(self, path: str) -> list[dict[str, Any]]:
        data = await self._request("GET", path)
        if not isinstance(data, list):
            raise LorApiError(f"Expected a list from {path}")
        return [item for item in data if isinstance(item, dict)]

    async def _put(self, path: str) -> None:
        await self._request("PUT", path, want_json=False)

    # ---- reads -------------------------------------------------------------
    async def get_status(self) -> dict[str, Any]:
        """GET /v1/player/status — everything the dashboard needs."""
        data = await self._request("GET", "status")
        if not isinstance(data, dict) or "playerMode" not in data:
            raise LorApiError("Response does not look like a Control Panel status")
        return data

    async def get_main_sequences(self) -> list[dict[str, Any]]:
        """Musical sequences of the running show (Show Player only)."""
        return await self._get_list("mainSequences")

    async def get_overrides(self) -> list[dict[str, Any]]:
        """Override sequences of the running show (Show Player only)."""
        return await self._get_list("overrides")

    async def get_cue_list(self) -> list[dict[str, Any]]:
        """Cues (Cue List Player only)."""
        return await self._get_list("cueList")

    # ---- commands ----------------------------------------------------------
    async def stop(self, option: StopOption) -> None:
        await self._put(f"stop/{option}")

    async def pause(self, option: StopOption) -> None:
        await self._put(f"pause/{option}")

    async def resume(self) -> None:
        await self._put("resume")

    async def skip_forward(self) -> None:
        await self._put("skipForward")

    async def repeat_current(self) -> None:
        await self._put("mainSequences/repeatCurrent")

    async def play_next(self, item_id: str) -> None:
        await self._put(f"mainSequences/playNext/{item_id}")

    async def reset_queue(self, item_ids: list[str]) -> None:
        await self._request("POST", "mainSequences/resetQueue", body={"ids": item_ids}, want_json=False)

    async def set_volume(self, level: int) -> None:
        await self._put(f"volumeLevel/{level}")

    async def set_dimming(self, level: int) -> None:
        await self._put(f"dimmingLevel/{level}")

    async def set_muted(self, muted: bool) -> None:
        await self._put(f"isMuted/{'true' if muted else 'false'}")

    async def play_override(self, override_id: str) -> None:
        await self._put(f"overrides/play/{override_id}")

    async def play_cue(self, cue_id: str) -> None:
        await self._put(f"cueList/play/{cue_id}")

    async def trigger(self, network: int | str, unit: str, circuit: int) -> None:
        """Same as a physical trigger: network-unit(hex)-circuit."""
        await self._put(f"trigger/{network}-{unit}-{circuit}")
