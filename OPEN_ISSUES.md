# Open issues

Tracked here until the project has a GitHub issue tracker.

## 1. Support two or more shows (multiple Control Panels)

Some people run more than one show, each with its own Control Panel. They'd add the integration once per
show.

**What already works:**
- The config flow allows several entries. Each is identified by `host:port`, so the same Control Panel
  can't be added twice.
- Each entry has its own coordinator and its own **Show controls** lock. Unlocking one show doesn't
  unlock another.
- The actions (`lightorama.play_override`, `fire_trigger`, …) take an optional `config_entry_id`. With
  more than one show, they require it.

**What doesn't work yet:**
- **Device name.** Every entry's device is named "Light-O-Rama", so the second show's entities get `_2`
  suffixes (for example `sensor.light_o_rama_player_status_2`). That's confusing and depends on the
  order the shows were added. Options:
  - Ask for a show name in the config flow ("Front Yard", "Church") and use it as the device name, which
    gives `sensor.front_yard_player_status`.
  - Use the entry title, and let people rename it.
- **Example dashboard.** `examples/dashboard.yaml` hard-codes `light_o_rama_*` entity IDs. Each show
  would need its own copy with its own entity IDs, or the README needs to explain how to point it at
  a different show.
- **Entry title.** It's currently "Light-O-Rama (host)". A show name would read better.
- **Tests.** Nothing tests two entries at once: separate locks, actions that need `config_entry_id`,
  and entity naming.

Decide before the first public release. Changing device and entity naming later is a breaking change
for anyone who has already built dashboards.

## 2. Behaviour of the real Control Panel API not yet confirmed

The mock is based on the docs and two real status responses. Still unconfirmed against a real
Control Panel:
- What PUT commands return, and how it reports a command sent in the wrong mode (for example
  `playNext` in Cue List mode).
- The status JSON while **paused**, **starting**, **waiting for a trigger**, **shutting down**, and in
  **live** (Cue List) mode.
- What happens after a scheduled show is stopped: does it stay stopped until the next scheduled show?
- Whether `resume` does anything while the show is already playing. The Resume button only appears
  while paused, so this is low risk.

Use **Download diagnostics** on the device page to capture real responses.

## 3. Things the REST API can't do

The API has no command to start a show (scheduled or on-demand) or to switch the player mode. Revisit
if a future Light-O-Rama release adds them; the docs say the API "is subject to change".

## 4. Before publishing

- Make the GitHub repo (`tsfischer/ha-lightorama`) public. HACS users can only add public repos.
- Submit an icon to [home-assistant/brands](https://github.com/home-assistant/brands), then remove
  `ignore: brands` from the CI workflow.
- Tag a first release (for example `v0.1.0`) so HACS offers a version rather than a commit.
