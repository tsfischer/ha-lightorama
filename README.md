# Light-O-Rama for Home Assistant

A Home Assistant integration for the [Light-O-Rama](https://www.lightorama.com/) (Lightorama) Control
Panel: monitor and safely control Christmas, Halloween and holiday light shows.

It uses the Control Panel's [REST API](https://www1.lightorama.com/help/rest-api-reference.htm) to show
what your display is doing: the current and next song, and the running and upcoming shows. Every control
is behind a lock, so a stray tap can't disrupt a show people are watching.

This is an unofficial integration, not affiliated with or endorsed by Light-O-Rama, Inc.

![A display's dashboard: now playing, up next, the schedule, and tonight's history](https://raw.githubusercontent.com/tsfischer/ha-lightorama/main/docs/dashboard.png)

## Installation

<!-- ha-marketplace:exclude-start -->
### Home Assistant 2026.11 and newer (Marketplace)

1. Go to **Settings → Marketplace**. You need an administrator account. On your first visit, accept
   the notice about community content.
2. Select **Add from link** (upper right). In **GitHub link**, enter
   `https://github.com/tsfischer/ha-lightorama`, then select **Add**. The first time, the Marketplace
   asks you to connect a GitHub account; follow its steps.
3. Open **Light-O-Rama** in the list, select **Install**, then **Install** again.
4. If the Marketplace says a restart is needed, use the repair under **Settings → System → Repairs**.

You can also add it from **⋮ → Custom repositories**, which has its own **Add from link** button and
lists the repositories you've added, with an option to remove them.

### Home Assistant 2026.10 and older (HACS)

1. In HACS, open **⋮ → Custom repositories**. Add `https://github.com/tsfischer/ha-lightorama`, choose
   the type **Integration**, and select **Add**.
2. Install **Light-O-Rama**, then restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

Then set up the Control Panel and add the integration.

## Control Panel setup

First, turn on the Control Panel's REST API. Do this on the show PC, the computer running the
Light-O-Rama Control Panel:

1. Open the **Light-O-Rama Control Panel**.
2. Click **Settings** at the bottom of the left-hand menu, then the **Integration** tab.
3. Turn **REST API** **On**.
4. Note the **Port** next to it. You'll enter it in Home Assistant. Keep the port shown, or click
   **Suggest Port** to get a free one.

![Control Panel Settings, Integration tab: REST API switched on, with its port](https://raw.githubusercontent.com/tsfischer/ha-lightorama/main/docs/control-panel-rest-api.png)

Then:

5. Allow that port through Windows Firewall on the show PC (inbound TCP).
6. Give the show PC a fixed IP address (a DHCP reservation on your router works).
7. In Home Assistant, go to **Settings → Devices & services → Add integration → Light-O-Rama**. Enter a
   display name, the show PC's IP address, and the port, plus an optional unlock PIN (see Show controls
   below). Add the integration once per display.

The REST API has no password and uses plain HTTP, so keep it on your home network. Tested with
Light-O-Rama Control Panel v6.6.12.

## Displays

A **display** is everything one Control Panel runs. (In Light-O-Rama, a *show* is a set of sequences
scheduled for a time window, like a daytime show and an evening show. A display runs many shows.) Add
the integration once per display, and give each one a **display name** such as "Front Yard" or
"Church". Entity IDs follow the name, for example `sensor.front_yard_player_status`.

The name is prefilled as **Light-O-Rama**. With one display you can keep it, which gives the IDs
below. Each display needs its own name. To rename a display later, rename its device (device page,
pencil icon); HA then offers to update the entity IDs to match.

## Entities

Each display's entities belong to one device named after the display. The IDs below use the default
name, so for "Front Yard" read `front_yard` wherever you see `light_o_rama`.

| Entity | State | Useful attributes |
| --- | --- | --- |
| `sensor.light_o_rama_player_status` | `disabled`, `idle`, `starting`, `waiting_for_trigger`, `playing`, `paused`, `shutting_down` | `player_mode` (disabled/show/live), `playback_state`, `sync_mode`, `pending_stop_option` |
| `sensor.light_o_rama_active_show` | Show name, or unknown when no show is running | `start_time`, `end_time`, `on_demand` |
| `sensor.light_o_rama_active_show_ends` | Timestamp: when the running show is scheduled to end (unknown for on-demand shows) | — |
| `sensor.light_o_rama_current_sequence` | Sequence name | `media_filename`, `duration` (s), `start_time`, `end_time`, `has_error`, `error_text` |
| `sensor.light_o_rama_current_sequence_ends` | Timestamp (dashboards show "in 1 minute") | — |
| `sensor.light_o_rama_next_sequence` | Next sequence name | `estimated_start`, `queue` (names), `queue_length`, `queue_duration` (s) |
| `sensor.light_o_rama_next_scheduled_show` | Name of the next show that hasn't started | `start_time`, `end_time`, `upcoming` (next 7 shows) |
| `sensor.light_o_rama_next_show_starts` | Timestamp | — |

The integration polls `GET /v1/player/status` every 5 seconds. If the show PC is off, entities go
*unavailable*, and they come back on their own once it answers again.

Played and remaining time aren't exposed as attributes on purpose. They change every poll and would
fill the recorder database. Use the `…_ends` timestamp sensor for countdowns.

## Show controls

Controls are **refused unless `lock.light_o_rama_show_controls` is unlocked**. The integration enforces
this for every command, whether it comes from a dashboard, the device page, an automation, a script or
a voice assistant.

- **Unlocking.** Unlock the "Show controls" lock. To require a PIN (4–10 digits), enter one when you
  add the display, or later under **Settings → Devices & services → Light-O-Rama → Configure**. Leave the
  PIN blank to allow unlocking without a PIN.
  With a PIN, Home Assistant also asks for it when you lock by hand, so it's checked then too.
- **Re-locking.** It locks again by itself after 2 minutes (configurable). It also re-locks when Home
  Assistant restarts or the options change, and you can lock it by hand. Using a control doesn't
  extend the window.

| Entity | What it does |
| --- | --- |
| `button.light_o_rama_stop_now` / `…_stop_after_song` | Stop the show (shutdown) now, or when the current song ends |
| `button.light_o_rama_pause_now` / `…_pause_after_song` | Pause now, or when the current song ends |
| `button.light_o_rama_resume` | Resume. Only available while the show is paused |
| `button.light_o_rama_skip_forward` | Skip to the next song |
| `button.light_o_rama_repeat_current_song` | Queue the current song to play again next |
| `select.light_o_rama_play_next` | Shows the next song. Pick another to play it next |
| `number.light_o_rama_volume` / `number.light_o_rama_master_dimmer` | Master volume and master light dimmer, 0–100 % |
| `switch.light_o_rama_mute` | Mute audio |

| Action | What it does |
| --- | --- |
| `lightorama.play_override` | Play an override sequence by name right away |
| `lightorama.play_cue` | Play a cue by name (Cue List mode) |
| `lightorama.fire_trigger` | Fire a trigger: network (0–15 or `AuxA`…), unit (hex `01`–`F0`), circuit (1–512) |
| `lightorama.set_queue` | Replace the upcoming queue with a list of song names |

An automation that needs to control the show takes the same two steps on purpose:

```yaml
- action: lock.unlock
  target: { entity_id: lock.light_o_rama_show_controls }
  data: { code: "1234" }   # only if you set a PIN
- action: button.press
  target: { entity_id: button.light_o_rama_stop_after_song }
```

The REST API has no command for starting a show or switching the player mode, so the integration
can't do those either.

## Dashboard

The integration includes a **dashboard strategy**, which builds a complete dashboard for a display.
You don't copy or edit any cards. It has these sections:

- **Now playing:** the current song, and the show with its time range. Countdowns to the end of the song and of the show, an offline warning, and the Show controls lock.
- **Controls:** this section only appears while the controls are unlocked. Mute is the speaker icon on its heading. Stop, pause, skip and mute ask "Are you sure?" first. On wide screens it sits beside Now playing.
- **Up next:** the next song, the queue, and the time left in the loop.
- **Schedule:** the next show and a table of the upcoming week.
- **Tonight:** a status history and a log of the songs played.

With show controls unlocked:

![The same dashboard with the Controls section showing](https://raw.githubusercontent.com/tsfischer/ha-lightorama/main/docs/dashboard-controls.png)

When you add a display, Home Assistant shows these steps with the display's name already filled in,
and also leaves them in your notifications for later. To add a display's dashboard:

1. Go to **Settings → Dashboards → Add dashboard → New dashboard from scratch**, name it (for example
   after your display), and open it.
2. Choose **⋮ → Edit dashboard → ⋮ → Raw configuration editor**, replace everything with the lines
   below, and **change `Front Yard` to your display's name**. That's the name you gave it when you
   added the integration; it's also the device name under **Settings → Devices & services →
   Light-O-Rama**. Capitals don't matter. Then save.

   ```yaml
   strategy:
     type: custom:lightorama
     display: Front Yard
   ```

   If the name doesn't match a display, the dashboard shows a message listing your displays' names.

If the dashboard shows **"Timeout waiting for strategy element ll-strategy-dashboard-lightorama"**,
reload the page. The browser loads the dashboard code when the page opens, so that's only needed once
after installing or updating the integration.

Repeat for each display. If you have only one display, or want one dashboard with a tab per display,
leave out the `display:` line.

The dashboard builds itself from the display's entities each time it loads. Renaming the display, or
updating the integration, updates the dashboard with no copying. It uses only built-in cards. To
change it, choose **⋮ → Edit dashboard → ⋮ → Take control**. That turns it into a normal dashboard you
edit yourself, but from then on it no longer updates itself.

<!-- ha-marketplace:exclude-start -->
## Development

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements_test.txt
.venv/bin/python -m pytest
```

### Mock Control Panel

`mock_server/lor_mock.py` imitates the REST API, so you can build and test without the show PC.
It follows a weekly schedule (an "offhours" daytime show, then an evening show), and as the clock
runs it starts and ends shows and moves through songs. It also accepts the documented commands
(pause, skip, play next, etc.).

```bash
uv run --with aiohttp mock_server/lor_mock.py --port 8888                     # real time
uv run --with aiohttp mock_server/lor_mock.py --port 8888 --fake-now 17:29:30  # just before the evening show
uv run --with aiohttp mock_server/lor_mock.py --port 8888 --speed 20           # 20x speed
uv run --with aiohttp mock_server/lor_mock.py --port 8888 --run-show "Main Show:120"  # a show running now, on the real clock
```

Mock-only helpers: `PUT /mock/mode/{disabled|show|live}`, `PUT /mock/startShow/{name}`, `PUT /mock/resumeSchedule`, `PUT /mock/runShow/{name}/{minutes}`
(restarts a scheduled show you stopped, standing in for the Control Panel),
`PUT /mock/endShow`, `GET /mock`.

### A throwaway Home Assistant for development

The test venv already contains Home Assistant, so you can run a full HA with its UI, separate from
your real one:

```bash
mkdir -p dev_config/custom_components dev_config/dashboards
ln -sfn ../../custom_components/lightorama dev_config/custom_components/lightorama
cp examples/dashboard.yaml dev_config/dashboards/lightorama.yaml
.venv/bin/hass -c dev_config
```

The test harness only installs part of HA. A full UI also needs the packages that the `default_config`
integrations require, so install them once into `.venv` at HA's pinned versions. Also give
`dev_config/configuration.yaml` an `http: server_host: 127.0.0.1` entry and a YAML-mode
`lovelace` dashboard that points at `dashboards/lightorama.yaml` (set `display:` there).
`dev_config/` is git-ignored.

Open http://localhost:8123, finish first-run setup, then add **Light-O-Rama** with host `127.0.0.1`
and port `8888`. After changing integration code or the strategy, restart `hass` and refresh the
browser.

The strategy is plain JavaScript (`custom_components/lightorama/frontend/lightorama-strategy.js`).
`tests/test_multi_display.py` runs it under Node.js against HA's real entity and device registries.

`tests/fixtures/` holds trimmed real Control Panel responses (GUIDs regenerated). The parser is
tested against them as well as the mock.
<!-- ha-marketplace:exclude-end -->

## License

MIT. See [LICENSE](LICENSE).
