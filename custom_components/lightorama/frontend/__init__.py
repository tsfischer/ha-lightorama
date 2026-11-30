"""Serve the dashboard strategy (lightorama-strategy.js) to HA's frontend.

Uses only public APIs: a static path on HA's web server plus
frontend.add_extra_js_url, which loads the module on every page so the
`custom:lightorama` dashboard strategy is available.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from homeassistant.core import HomeAssistant

from ..const import DOMAIN

STRATEGY_FILE = Path(__file__).parent / "lightorama-strategy.js"
STRATEGY_URL = f"/{DOMAIN}_static/lightorama-strategy.js"


def _file_hash() -> str:
    return hashlib.sha256(STRATEGY_FILE.read_bytes()).hexdigest()[:12]


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Make the strategy available, if HA's frontend is running."""
    # Without the frontend (e.g. headless or in tests) there's nothing to serve to.
    if "frontend" not in hass.config.components or hass.http is None:
        return
    # Imported here so the integration doesn't need the frontend just to load.
    from homeassistant.components.frontend import add_extra_js_url
    from homeassistant.components.http import StaticPathConfig

    await hass.http.async_register_static_paths(
        [StaticPathConfig(STRATEGY_URL, str(STRATEGY_FILE), cache_headers=False)]
    )
    # The content hash makes browsers fetch the new file after an update.
    version = await hass.async_add_executor_job(_file_hash)
    add_extra_js_url(hass, f"{STRATEGY_URL}?v={version}")
