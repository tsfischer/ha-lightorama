"""Tell people how to add a display's dashboard, right when they add the display.

The README explains it, but after installing from the Marketplace people go
straight to setup and never see the README again. So:
  * the config flow's success message shows the steps (translations:
    config.create_entry.default), and
  * one notification with the same steps is left behind for later. It's keyed
    to the display, so re-adding a display replaces it, and deleting the
    display removes it. It's created only when a display is added, never on
    restarts or updates.
"""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import slugify

from .const import DOMAIN


def notification_id(display_name: str) -> str:
    return f"{DOMAIN}_dashboard_{slugify(display_name)}"


def dashboard_steps(display_name: str) -> str:
    """Markdown: how to add this display's dashboard (name already filled in)."""
    return (
        "To add its dashboard: go to **Settings → Dashboards → Add dashboard → New dashboard from "
        "scratch**, open it, choose **⋮ → Edit dashboard → ⋮ → Raw configuration editor**, "
        "replace everything with the lines below, and save.\n\n"
        "```yaml\n"
        "strategy:\n"
        "  type: custom:lightorama\n"
        f"  display: {display_name}\n"
        "```\n\n"
        "If it shows a timeout message, reload the page once."
    )


@callback
def async_notify(hass: HomeAssistant, display_name: str) -> None:
    persistent_notification.async_create(
        hass,
        dashboard_steps(display_name),
        title=f"Add a dashboard for {display_name}",
        notification_id=notification_id(display_name),
    )


@callback
def async_dismiss(hass: HomeAssistant, display_name: str) -> None:
    persistent_notification.async_dismiss(hass, notification_id(display_name))
