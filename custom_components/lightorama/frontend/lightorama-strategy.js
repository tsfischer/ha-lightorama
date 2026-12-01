/**
 * Light-O-Rama dashboard strategy — builds a display's dashboard automatically.
 *
 * Use it in a dashboard's raw configuration:
 *
 *   strategy:
 *     type: custom:lightorama
 *     display: Front Yard      # optional when you have only one display
 *
 * It finds the display's entities by their translation keys (not entity IDs),
 * so renaming the display or its entities doesn't break it, and new versions
 * of the integration update the dashboard without any copying or pasting.
 * Disabled entities are simply left out. To customise the result, use
 * "Take control" in the dashboard's edit menu.
 *
 * Uses only HA's documented custom-strategy API: a custom element named
 * ll-strategy-dashboard-<name> with a static generate(config, hass).
 */

const DOMAIN = "lightorama";

/** All Light-O-Rama displays: [{ id, name, entities: { translation_key: entity_id } }]. */
export function findDisplays(hass) {
  const byDevice = new Map();
  for (const entry of Object.values(hass.entities || {})) {
    if (entry.platform !== DOMAIN || !entry.device_id || !entry.translation_key) continue;
    if (!byDevice.has(entry.device_id)) byDevice.set(entry.device_id, {});
    byDevice.get(entry.device_id)[entry.translation_key] = entry.entity_id;
  }
  return [...byDevice.entries()]
    .map(([id, entities]) => {
      const device = (hass.devices || {})[id] || {};
      return { id, name: device.name_by_user || device.name || id, entities };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

const slug = (text) =>
  String(text)
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "display";

const messageView = (title, text) => ({
  title,
  path: "lightorama",
  icon: "mdi:string-lights",
  type: "sections",
  sections: [{ type: "grid", cards: [{ type: "markdown", content: text }] }],
});

/** One "sections" view for one display. */
export function buildView(display) {
  const e = display.entities;
  const keep = (cards) => cards.filter(Boolean);

  const press = (key, confirm) => ({
    action: "perform-action",
    perform_action: "button.press",
    target: { entity_id: e[key] },
    ...(confirm ? { confirmation: { text: confirm } } : {}),
  });
  const tile = (key, name, columns = 6, extra = {}) =>
    e[key] ? { type: "tile", entity: e[key], name, grid_options: { columns }, ...extra } : null;
  const buttonTile = (key, name, { columns = 6, color, confirm, visibility } = {}) =>
    e[key]
      ? {
          type: "tile",
          entity: e[key],
          name,
          hide_state: true,
          grid_options: { columns },
          ...(color ? { color } : {}),
          ...(visibility ? { visibility } : {}),
          tap_action: press(key, confirm),
          icon_tap_action: press(key, confirm),
        }
      : null;
  const whenStatus = (condition) =>
    e.player_status ? [{ condition: "state", entity: e.player_status, ...condition }] : undefined;

  // ---- Now playing --------------------------------------------------------
  const nowPlaying = {
    type: "grid",
    cards: keep([
      { type: "heading", heading: "Now playing", icon: "mdi:music-circle" },
      e.player_status && {
        type: "conditional",
        conditions: [{ condition: "state", entity: e.player_status, state: "unavailable" }],
        card: {
          type: "markdown",
          content:
            "⚠️ **Can't reach the show PC.** Check that it's on, the Control Panel is running, and the REST API is enabled.",
        },
      },
      e.player_status && {
        type: "markdown",
        grid_options: { columns: "full" },
        content: `{%- set status = states('${e.player_status}') %}
{%- set show = states('${e.active_show}') %}
{%- set song = states('${e.current_sequence}') %}
{%- set s_start = state_attr('${e.active_show}', 'start_time') %}
{%- set s_end = state_attr('${e.active_show}', 'end_time') %}
{%- set span = (as_local(as_datetime(s_start | string)).strftime('%-I:%M %p') ~ ' – ' ~ as_local(as_datetime(s_end | string)).strftime('%-I:%M %p')) if s_start and s_end else '' %}
{%- if not span and state_attr('${e.active_show}', 'on_demand') %}{% set span = 'on demand' %}{% endif %}
{%- if status in ['playing', 'shutting_down'] and song not in ['unknown', 'unavailable'] %}
## 🎵 {{ song }}
{{ show }}{% if span %} · {{ span }}{% endif %}{% if status == 'shutting_down' %} · *shutting down*{% endif %}
{%- elif status == 'paused' %}
## ⏸️ Paused · {{ song }}
{{ show }}{% if span %} · {{ span }}{% endif %}
{%- elif status == 'disabled' %}
## 💤 Player disabled
{%- elif status == 'unavailable' %}
## Show PC offline
{%- else %}
{%- set next = states('${e.next_scheduled_show}') %}
{%- set at = states('${e.next_show_start}') | as_datetime %}
## 🌙 No show running
{%- if at %}
Next up: **{{ next }}**, {{ as_local(at).strftime('%a %-I:%M %p') }}
{%- endif %}
{%- endif %}`,
      },
      tile("current_sequence", "Song"),
      tile("current_sequence_end", "Song ends"),
      tile("active_show", "Show"),
      tile("active_show_end", "Show ends"),
      tile("player_status", "Status", "full"),
      tile("show_controls", "Show controls", "full", {
        state_content: ["state", "unlocked_until"],
        // Opens the lock dialog, which asks for the PIN if one is set.
        tap_action: { action: "more-info" },
        icon_tap_action: { action: "more-info" },
      }),
    ]),
  };

  // ---- Controls (only while unlocked) -------------------------------------
  const stopWarning =
    "Home Assistant can't restart it. It can only be restarted from the Light-O-Rama Control Panel on the show PC.";
  const notPaused = whenStatus({ state_not: "paused" });
  // Controls spans two columns on wide screens so it sits beside Now playing
  // at about the same height (a tall single column left big gaps). Tile
  // widths are in that 24-column grid; on a phone it folds to 12 columns.
  const controls = e.show_controls && {
    type: "grid",
    column_span: 2,
    visibility: [{ condition: "state", entity: e.show_controls, state: "unlocked" }],
    cards: keep([
      {
        type: "heading",
        heading: "Controls",
        icon: "mdi:shield-lock-open",
        badges: [
          e.mute && {
            type: "entity",
            entity: e.mute,
            show_state: false, // icon only: "Off" beside a speaker reads like "sound off"
            show_icon: true,
            tap_action: { action: "toggle", confirmation: { text: "Mute or unmute the show audio?" } },
          },
          { type: "entity", entity: e.show_controls, show_state: true, tap_action: { action: "toggle" } },
        ].filter(Boolean),
      },
      buttonTile("stop_after_song", "Stop after song", {
        confirm: `End the show after this song finishes? ${stopWarning}`,
      }),
      buttonTile("stop_now", "Stop now", {
        color: "red",
        confirm: `Stop the show RIGHT NOW? Lights and music cut off for anyone watching, and ${stopWarning.charAt(0).toLowerCase()}${stopWarning.slice(1)}`,
      }),
      buttonTile("pause_after_song", "Pause after song", {
        visibility: notPaused,
        confirm: "Pause the show when this song ends?",
      }),
      buttonTile("pause_now", "Pause now", {
        color: "amber",
        visibility: notPaused,
        confirm: "Pause the show RIGHT NOW? Viewers will see it freeze.",
      }),
      // Takes the Pause buttons' place while the show is paused.
      buttonTile("resume", "Resume", { color: "green", columns: 12, visibility: whenStatus({ state: "paused" }) }),
      buttonTile("skip_forward", "Skip song", { columns: 12, confirm: "Skip to the next song now?" }),
      buttonTile("repeat_current", "Repeat next", { columns: 12 }),
      tile("play_next", "Play next", 12, { features: [{ type: "select-options" }] }),
      tile("volume", "Volume", 6, { features: [{ type: "numeric-input", style: "slider" }] }),
      tile("master_dimmer", "Dimmer", 6, { features: [{ type: "numeric-input", style: "slider" }] }),
      // Mute is a badge on the heading.
    ]),
  };

  // ---- Up next ------------------------------------------------------------
  const upNext = e.next_sequence && {
    type: "grid",
    cards: [
      { type: "heading", heading: "Up next", icon: "mdi:playlist-music" },
      tile("next_sequence", "Next song", "full"),
      {
        type: "markdown",
        grid_options: { columns: "full" },
        content: `{%- set q = state_attr('${e.next_sequence}', 'queue') or [] %}
{%- set total = state_attr('${e.next_sequence}', 'queue_duration') %}
{%- if q %}
{%- for name in q[:8] %}
{{ loop.index }}. {{ name }}
{%- endfor %}

{% if q | count > 8 %}…and {{ q | count - 8 }} more · {% endif %}
{%- if total %}{{ (total / 60) | round(0) | int }} min left in this loop{% endif %}
{%- else %}
*Nothing queued.*
{%- endif %}`,
      },
    ],
  };

  // ---- Schedule -----------------------------------------------------------
  const schedule = e.next_scheduled_show && {
    type: "grid",
    cards: keep([
      { type: "heading", heading: "Schedule", icon: "mdi:calendar-clock" },
      tile("next_scheduled_show", "Next show"),
      tile("next_show_start", "Starts"),
      {
        type: "markdown",
        grid_options: { columns: "full" },
        content: `{%- set shows = state_attr('${e.next_scheduled_show}', 'upcoming') or [] %}
{%- if shows %}
| Day | Show | Time |
|:--|:--|:--|
{%- for s in shows %}
{%- set a = as_local(as_datetime(s.start_time | string)) %}
{%- set b = as_local(as_datetime(s.end_time | string)) if s.end_time else none %}
| {{ a.strftime('%a %b %-d') }} | {{ s.name }} | {{ a.strftime('%-I:%M %p') }}{% if b %} – {{ b.strftime('%-I:%M %p') }}{% endif %} |
{%- endfor %}
{%- else %}
*No upcoming shows.*
{%- endif %}`,
      },
    ]),
  };

  // ---- History ------------------------------------------------------------
  const historyEntities = keep([
    e.player_status && { entity: e.player_status, name: "Status" },
    e.active_show && { entity: e.active_show, name: "Show" },
  ]);
  const history = historyEntities.length && {
    type: "grid",
    column_span: 3,
    cards: keep([
      { type: "heading", heading: "Tonight", icon: "mdi:history" },
      { type: "history-graph", hours_to_show: 6, grid_options: { columns: "full" }, entities: historyEntities },
      e.current_sequence && {
        type: "logbook",
        title: "Songs played",
        hours_to_show: 6,
        grid_options: { columns: "full" },
        target: { entity_id: e.current_sequence },
      },
    ]),
  };

  return {
    // No icon: HA shows a view's icon *instead of* its title in the tab bar,
    // and with several displays the tabs must show their names.
    title: display.name,
    path: slug(display.name),
    type: "sections",
    max_columns: 3,
    // Let later sections fill gaps (e.g. Up next beside Now playing when the
    // two-column Controls section wraps to its own row on medium screens).
    dense_section_placement: true,
    sections: keep([nowPlaying, controls, upNext, schedule, history]),
  };
}

/** The whole dashboard for a strategy config ({ display?: string }). */
export function generateDashboard(config, hass) {
  const displays = findDisplays(hass);
  if (displays.length === 0) {
    return {
      views: [
        messageView(
          "Light-O-Rama",
          "No Light-O-Rama displays found. Add one under **Settings → Devices & services → Add integration → Light-O-Rama**.",
        ),
      ],
    };
  }
  const wanted = config && config.display != null ? String(config.display).trim() : "";
  if (!wanted) {
    // One display: just it. Several: one tab per display.
    return { views: displays.map(buildView) };
  }
  const match = displays.find(
    (d) => d.name.toLowerCase() === wanted.toLowerCase() || slug(d.name) === slug(wanted) || d.id === wanted,
  );
  if (!match) {
    return {
      views: [
        messageView(
          "Light-O-Rama",
          `No Light-O-Rama display named **${wanted}**. Available: ${displays.map((d) => `**${d.name}**`).join(", ")}.\n\nSet \`display:\` in this dashboard's raw configuration to one of those names.`,
        ),
      ],
    };
  }
  return { title: match.name, views: [buildView(match)] };
}

// ---- Registration ---------------------------------------------------------
//
// HA looks the strategy up as the custom element ll-strategy-dashboard-lightorama.
//
// Don't define it as soon as this file loads. In Chrome, HA's frontend swaps
// window.customElements for a "scoped custom element registry" polyfill when
// its app bundle loads. This small file usually loads first, so an immediate
// define lands in the browser's native registry, where HA never looks; the
// dashboard then times out waiting. (Safari has the feature natively, so it
// worked there.) Instead, wait until HA's own <home-assistant> element is
// defined in the *current* registry, which means any swap has happened, and
// define the strategy there.

export const STRATEGY_ELEMENT = "ll-strategy-dashboard-lightorama";
const POLL_MS = 50;
const GIVE_UP_MS = 60000;

/** Define the strategy in the current registry once HA's app is ready. Returns true when done. */
export function tryRegister(win) {
  const registry = win.customElements;
  if (!registry) return false;
  if (registry.get(STRATEGY_ELEMENT)) return true;
  if (!registry.get("home-assistant")) return false; // HA's app (and any registry swap) not ready yet
  // Extend the HTMLElement of this moment, in case the polyfill replaced it too.
  class LightORamaDashboardStrategy extends win.HTMLElement {
    static async generate(config, hass) {
      return generateDashboard(config, hass);
    }
  }
  registry.define(STRATEGY_ELEMENT, LightORamaDashboardStrategy);
  return true;
}

/** Keep trying until HA's app is ready (or give up quietly, e.g. on the login page). */
export function registerWhenReady(win, { pollMs = POLL_MS, giveUpMs = GIVE_UP_MS } = {}) {
  const started = Date.now();
  const attempt = () => {
    try {
      if (tryRegister(win)) return;
    } catch (err) {
      console.error("Light-O-Rama: couldn't register the dashboard strategy", err);
      return;
    }
    if (Date.now() - started < giveUpMs) win.setTimeout(attempt, pollMs);
  };
  attempt();
}

// In a browser, start now. (The Node tests import this file without a window.)
if (typeof window !== "undefined" && window.customElements) {
  registerWhenReady(window);
}
