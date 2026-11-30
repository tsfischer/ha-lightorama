# Open issues

Tracked here until the project has a GitHub issue tracker.

## 1. Multiple displays — done

Each display (Control Panel) gets a unique **Display name**, prefilled as "Light-O-Rama", which names
its device and entity IDs. Each display has its own lock, actions need a `config_entry_id` once there
are two displays, and the `custom:lightorama` dashboard strategy builds each display's dashboard.
Tests cover two displays side by side.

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
