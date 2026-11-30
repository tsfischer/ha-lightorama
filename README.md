# Light-O-Rama for Home Assistant

A custom integration that reads the status of a [Light-O-Rama](https://www.lightorama.com/) Control Panel
through its [REST API](https://www1.lightorama.com/help/rest-api-reference.htm).

**Status: read-only.** It shows what the show is doing; it doesn't control it (yet).

## Entities

All entities belong to one device, **Light-O-Rama**.

| Entity | State | Useful attributes |
| --- | --- | --- |
| `sensor.light_o_rama_player_status` | `disabled`, `idle`, `starting`, `waiting_for_trigger`, `playing`, `paused`, `shutting_down` | `player_mode` (disabled/show/live), `playback_state`, `sync_mode`, `pending_stop_option` |
| `sensor.light_o_rama_active_show` | Show name, or unknown when no show is running | `start_time`, `end_time`, `on_demand` |
| `sensor.light_o_rama_current_sequence` | Sequence name | `media_filename`, `duration` (s), `start_time`, `end_time`, `has_error`, `error_text` |
| `sensor.light_o_rama_current_sequence_ends` | Timestamp (dashboards show "in 1 minute") | — |
| `sensor.light_o_rama_next_sequence` | Next sequence name | `estimated_start`, `queue` (names), `queue_length`, `queue_duration` (s) |
| `sensor.light_o_rama_next_scheduled_show` | Name of the next show that hasn't started | `start_time`, `end_time`, `upcoming` (next 7 shows) |
| `sensor.light_o_rama_next_show_starts` | Timestamp | — |

The integration polls `GET /v1/player/status` every 5 seconds. If the show PC is off, entities go
*unavailable*, and they come back on their own once it answers again.

Played and remaining time aren't exposed as attributes on purpose. They change every poll and would
fill the recorder database. Use the `…_ends` timestamp sensor for countdowns.

## Installation (HACS)

1. In HACS, open **⋮ → Custom repositories**, add this repository's GitHub URL, and choose category **Integration**.
2. Install **Light-O-Rama**, then restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration → Light-O-Rama**.

## Control Panel setup

1. In the Light-O-Rama Control Panel, open **Settings → Integration** and enable the **REST API**. Pick a port.
2. Allow that port through Windows Firewall on the show PC (inbound TCP).
3. Give the show PC a fixed IP (a DHCP reservation works).
4. In Home Assistant, enter the show PC's IP and that port.

The REST API has no authentication and uses plain HTTP, so keep it on your home network.

## Example dashboard

[`examples/dashboard.yaml`](examples/dashboard.yaml) is a complete show dashboard. It has these sections:

- **Now playing:** current song and show, a countdown to the end of the song, and an offline warning.
- **Up next:** the next song, the queue, and the time left in the loop.
- **Schedule:** the next show and a table of the upcoming week.
- **Tonight:** a status history and a log of the songs played.

It only uses built-in cards. To add it, go to **Settings → Dashboards → Add dashboard**, open the new
dashboard, choose **⋮ → Edit dashboard → ⋮ → Raw configuration editor**, and paste the file in.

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
```

Mock-only helpers: `PUT /mock/mode/{disabled|show|live}`, `PUT /mock/startShow/{name}`,
`PUT /mock/endShow`, `GET /mock`.

### A throwaway Home Assistant for development

The test venv already contains Home Assistant, so you can run a full HA with its UI, separate from
your real one:

```bash
mkdir -p dev_config/custom_components dev_config/dashboards
ln -sfn ../../custom_components/lightorama dev_config/custom_components/lightorama
ln -sfn ../../examples/dashboard.yaml dev_config/dashboards/lightorama.yaml
.venv/bin/hass -c dev_config
```

The test harness only installs part of HA. A full UI also needs the packages that the `default_config`
integrations require, so install them once into `.venv` at HA's pinned versions. Also give
`dev_config/configuration.yaml` an `http: server_host: 127.0.0.1` entry and a YAML-mode
`lovelace` dashboard that points at `dashboards/lightorama.yaml`. `dev_config/` is git-ignored.

Open http://localhost:8123, finish first-run setup, then add **Light-O-Rama** with host `127.0.0.1`
and port `8888`. After changing integration code, restart `hass`. After editing the dashboard YAML,
refresh the browser.

`tests/fixtures/` holds trimmed real Control Panel responses (GUIDs regenerated). The parser is
tested against them as well as the mock.
