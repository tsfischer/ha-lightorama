"""Two displays (two Control Panels) side by side."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lightorama.const import DOMAIN

STRATEGY = Path(__file__).parents[1] / "custom_components/lightorama/frontend/lightorama-strategy.js"


async def _add(hass: HomeAssistant, server, name: str) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=name,
        unique_id=f"127.0.0.1:{server.port}",
        data={CONF_NAME: name, CONF_HOST: "127.0.0.1", CONF_PORT: server.port},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _call(hass: HomeAssistant, domain: str, service: str, data: dict) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture
async def two_displays(hass: HomeAssistant, lor_server, lor_server_2, freezer):
    from datetime import timedelta

    freezer.tick(timedelta(seconds=15))  # both mocks: Main Show running
    front = await _add(hass, lor_server[0], "Front Yard")
    church = await _add(hass, lor_server_2[0], "Church")
    return front, church, lor_server[1], lor_server_2[1]


async def test_entity_ids_follow_display_names(hass: HomeAssistant, two_displays) -> None:
    assert hass.states.get("sensor.front_yard_player_status").state == "playing"
    assert hass.states.get("sensor.church_player_status").state == "playing"
    assert hass.states.get("lock.front_yard_show_controls") is not None
    assert hass.states.get("lock.church_show_controls") is not None
    # No collisions, so no _2 suffixes anywhere.
    assert not [s for s in hass.states.async_entity_ids() if s.endswith("_2")]


async def test_locks_and_actions_are_per_display(hass: HomeAssistant, two_displays) -> None:
    front, _, front_player, church_player = two_displays
    await _call(hass, "lock", "unlock", {"entity_id": "lock.front_yard_show_controls"})
    assert hass.states.get("lock.church_show_controls").state == "locked"

    # Church is still locked.
    with pytest.raises(ServiceValidationError):
        await _call(hass, "number", "set_value", {"entity_id": "number.church_volume", "value": 10})
    await _call(hass, "number", "set_value", {"entity_id": "number.front_yard_volume", "value": 10})
    assert (front_player.volume, church_player.volume) == (10, 56)

    # With two displays, actions must say which one.
    with pytest.raises(ServiceValidationError) as err:
        await _call(hass, DOMAIN, "fire_trigger", {"network": 0, "unit": "0A", "circuit": 1})
    assert err.value.translation_key == "entry_required"
    await _call(
        hass,
        DOMAIN,
        "fire_trigger",
        {"config_entry_id": front.entry_id, "network": 0, "unit": "0A", "circuit": 1},
    )
    assert (front_player.last_trigger, church_player.last_trigger) == ("0-0A-1", None)


def _frontend_hass(hass: HomeAssistant) -> dict:
    """The registries in the shape the frontend's hass.entities / hass.devices have."""
    ent_reg, dev_reg = er.async_get(hass), dr.async_get(hass)
    entities = {
        e.entity_id: {
            "entity_id": e.entity_id,
            "device_id": e.device_id,
            "platform": e.platform,
            "translation_key": e.translation_key,
        }
        for e in ent_reg.entities.values()
        if not e.disabled
    }
    devices = {
        d.id: {"id": d.id, "name": d.name, "name_by_user": d.name_by_user} for d in dev_reg.devices.values()
    }
    return {"entities": entities, "devices": devices}


def _run_strategy(tmp_path: Path, hass_json: dict, configs: list[dict]) -> list[dict]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed")
    # Copy as .mjs so Node treats it as an ES module.
    shutil.copy(STRATEGY, tmp_path / "strategy.mjs")
    (tmp_path / "run.mjs").write_text(
        'import { generateDashboard } from "./strategy.mjs";\n'
        'import { readFileSync } from "fs";\n'
        'const { hass, configs } = JSON.parse(readFileSync(process.argv[2], "utf8"));\n'
        "console.log(JSON.stringify(configs.map((c) => generateDashboard(c, hass))));\n"
    )
    (tmp_path / "input.json").write_text(json.dumps({"hass": hass_json, "configs": configs}))
    out = subprocess.run(
        [node, str(tmp_path / "run.mjs"), str(tmp_path / "input.json")],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(out.stdout)


_ENTITY_ID = re.compile(r"\b(?:sensor|lock|button|select|number|switch)\.[a-z0-9_]+")


async def test_dashboard_strategy(hass: HomeAssistant, two_displays, tmp_path: Path) -> None:
    _, church, _, _ = two_displays
    # Renaming a device in HA (name_by_user) is what the strategy should follow.
    dev_reg = dr.async_get(hass)
    church_device = dev_reg.async_get_device(identifiers={(DOMAIN, church.entry_id)})
    dev_reg.async_update_device(church_device.id, name_by_user="Chapel")

    hass_json = _frontend_hass(hass)
    by_display = {
        prefix: {eid for eid in hass.states.async_entity_ids() if eid.split(".", 1)[1].startswith(prefix)}
        for prefix in ("front_yard_", "church_")
    }
    configs = [{"display": "Front Yard"}, {"display": "chapel"}, {}, {"display": "Nope"}]
    front_dash, chapel_dash, all_dash, missing = _run_strategy(tmp_path, hass_json, configs)

    for dash, prefix, title in (
        (front_dash, "front_yard_", "Front Yard"),
        (chapel_dash, "church_", "Chapel"),
    ):
        assert [v["title"] for v in dash["views"]] == [title]
        assert "icon" not in dash["views"][0]  # tabs must show display names, not identical icons
        used = set(_ENTITY_ID.findall(json.dumps(dash))) - {"button.press"}  # an action, not an entity
        assert used <= set(hass.states.async_entity_ids()), "dashboard references unknown entities"
        assert all(eid.split(".", 1)[1].startswith(prefix) for eid in used), "mixed displays"
        assert used == by_display[prefix], f"entities missing from dashboard: {by_display[prefix] - used}"
        headings = [s["cards"][0].get("heading") for s in dash["views"][0]["sections"]]
        assert headings == ["Now playing", "Controls", "Up next", "Schedule", "Tonight"]
        controls = dash["views"][0]["sections"][1]
        assert controls["visibility"][0]["state"] == "unlocked"  # only while unlocked
        # Wide-screen layout: Controls spans two columns, gaps get filled.
        assert controls["column_span"] == 2
        assert dash["views"][0]["dense_section_placement"] is True
        badge_entities = [b["entity"] for b in controls["cards"][0]["badges"]]
        assert badge_entities[0].endswith("_mute") and badge_entities[1].endswith("_show_controls")

    # No display chosen: one tab per display.
    assert sorted(v["title"] for v in all_dash["views"]) == ["Chapel", "Front Yard"]
    # Unknown display: a helpful message instead of a broken dashboard.
    text = json.dumps(missing)
    assert "Nope" in text and "Front Yard" in text and "Chapel" in text


def test_strategy_registers_in_has_replacement_registry(tmp_path: Path) -> None:
    """Chrome: HA swaps window.customElements for a polyfill after this file loads.

    The strategy must end up in the registry HA uses (the replacement), not
    the original one, or the dashboard times out waiting for it.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed")
    shutil.copy(STRATEGY, tmp_path / "strategy.mjs")
    (tmp_path / "swap.mjs").write_text(
        """
import { registerWhenReady, STRATEGY_ELEMENT } from "./strategy.mjs";
class Registry {
  constructor(label) { this.label = label; this.defs = new Map(); }
  get(name) { return this.defs.get(name); }
  define(name, cls) {
    if (this.defs.has(name)) throw new Error(`${name} already defined in ${this.label}`);
    this.defs.set(name, cls);
  }
}
const native = new Registry("native");
const win = { customElements: native, HTMLElement: class {}, setTimeout };
registerWhenReady(win, { pollMs: 5, giveUpMs: 2000 });
// HA's app bundle arrives later: it installs a replacement registry and defines its own element.
setTimeout(() => {
  const polyfill = new Registry("polyfill");
  win.customElements = polyfill;
  win.HTMLElement = class {};
  polyfill.define("home-assistant", class {});
}, 40);
setTimeout(() => {
  const cls = win.customElements.get(STRATEGY_ELEMENT);
  console.log(JSON.stringify({
    inReplacement: Boolean(cls),
    inNative: Boolean(native.get(STRATEGY_ELEMENT)),
    hasGenerate: typeof (cls && cls.generate),
    extendsCurrentHTMLElement: Boolean(cls && cls.prototype instanceof win.HTMLElement),
  }));
}, 200);
"""
    )
    out = subprocess.run(
        [node, str(tmp_path / "swap.mjs")], capture_output=True, text=True, check=True, timeout=30
    )
    assert json.loads(out.stdout) == {
        "inReplacement": True,
        "inNative": False,
        "hasGenerate": "function",
        "extendsCurrentHTMLElement": True,
    }


async def test_dashboard_templates_render(hass: HomeAssistant, two_displays, tmp_path: Path) -> None:
    """Every markdown card the strategy builds renders in HA's real template engine."""
    from homeassistant.helpers.template import Template

    await hass.config.async_set_time_zone("America/New_York")  # the mocks' local time
    (dash,) = _run_strategy(tmp_path, _frontend_hass(hass), [{"display": "Front Yard"}])

    def markdown(node):
        if isinstance(node, dict):
            if node.get("type") == "markdown":
                yield node["content"]
            for value in node.values():
                yield from markdown(value)
        elif isinstance(node, list):
            for value in node:
                yield from markdown(value)

    rendered = [Template(content, hass).async_render(parse_result=False) for content in markdown(dash)]
    hero = rendered[1]  # [0] is the "can't reach the show PC" card
    assert "## 🎵 01Rockin Around" in hero
    assert "Main Show · 5:30 PM – 9:30 PM" in hero
    queue = next(r for r in rendered if "1. P1offhours" in r)
    assert "min left in this loop" in queue
    schedule = next(r for r in rendered if "| Day | Show | Time |" in r)
    assert "offhours" in schedule


async def test_dashboard_heading_on_demand(
    hass: HomeAssistant, two_displays, freezer, tmp_path: Path
) -> None:
    """On-demand shows have no times; the heading says so instead of looking empty."""
    from datetime import timedelta

    from homeassistant.helpers.template import Template
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    _, _, front_player, _ = two_displays
    front_player.start_on_demand("Encore")
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    (dash,) = _run_strategy(tmp_path, _frontend_hass(hass), [{"display": "Front Yard"}])
    hero = dash["views"][0]["sections"][0]["cards"][2]["content"]
    rendered = Template(hero, hass).async_render(parse_result=False)
    assert "Encore · on demand" in rendered
