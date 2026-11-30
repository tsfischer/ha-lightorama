"""Shared fixtures.

Tests run the real mock server (mock_server/lor_mock.py) on 127.0.0.1 and
point the integration at it, so the integration and the mock are exercised
together. Time is frozen with `freezer`, which also drives the mock's clock.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiohttp.test_utils import TestServer

from mock_server.lor_mock import MockPlayer, create_app

SHOW_TZ = ZoneInfo("America/New_York")
# A Monday, 10 seconds before the mock's 17:30 "Main Show".
START = datetime(2026, 11, 30, 17, 29, 50, tzinfo=SHOW_TZ)
FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let HA load integrations from custom_components/."""
    return


async def _start_mock() -> tuple[TestServer, MockPlayer]:
    player = MockPlayer(now_fn=lambda: datetime.now(SHOW_TZ))
    server = TestServer(create_app(player), host="127.0.0.1")
    await server.start_server()
    return server, player


@pytest.fixture
async def lor_server(socket_enabled, freezer) -> AsyncIterator[tuple[TestServer, MockPlayer]]:
    # HA's test plugin blocks sockets by default; we only open one on localhost.
    freezer.move_to(START)
    server, player = await _start_mock()
    yield server, player
    await server.close()


@pytest.fixture
async def lor_server_2(lor_server) -> AsyncIterator[tuple[TestServer, MockPlayer]]:
    """A second, independent Control Panel (for multi-display tests)."""
    server, player = await _start_mock()
    yield server, player
    await server.close()
