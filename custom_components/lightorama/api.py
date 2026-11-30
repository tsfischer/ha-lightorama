"""Minimal async client for the Light-O-Rama Control Panel REST API (v1).

Kept free of Home Assistant imports so it can be reused or tested on its own.
Only read endpoints for now; commands come later.
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp
from yarl import URL

from .const import REQUEST_TIMEOUT


class LorApiError(Exception):
    """The Control Panel answered, but not with what we expected."""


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

    async def _get(self, path: str) -> Any:
        url = self._base / path
        try:
            async with asyncio.timeout(self._timeout):
                async with self._session.get(url) as resp:
                    if resp.status >= 400:
                        text = await resp.text()
                        raise LorApiError(f"HTTP {resp.status} from {path}: {text[:200]}")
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

    async def get_status(self) -> dict[str, Any]:
        """GET /v1/player/status — everything the dashboard needs."""
        data = await self._get("status")
        if not isinstance(data, dict) or "playerMode" not in data:
            raise LorApiError("Response does not look like a Control Panel status")
        return data
