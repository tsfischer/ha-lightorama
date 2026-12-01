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

Since HA 2026.11, HACS is built into Home Assistant as the **Marketplace** (Settings → Marketplace).
HA 2026.10 and older still use standalone HACS. On the publishing side the names haven't changed:
`hacs.json`, the HACS action and the `hacs/default` catalog are still what the Marketplace uses.
Source: https://contributors.home-assistant.io/marketplace/reference/repository-structure/

- Make the GitHub repo (`tsfischer/ha-lightorama`) public. The Marketplace and HACS only read public
  repos.
- Publish a full GitHub release, not just a tag (for example `v0.1.0`). The catalog requires one.
- Icon: bundled as `custom_components/lightorama/brand/icon.png` and `icon@2x.png`, which the
  Marketplace reads. Once the repo is public, check that the HACS action accepts it, then remove
  `ignore: brands` from the CI workflow. If HA's Devices & services page still shows "icon not
  available", also submit it to [home-assistant/brands](https://github.com/home-assistant/brands)
  under `custom_integrations/lightorama/`. HA 2026.2 only reads icons from there.
- The HACS action's `images` check may want a picture in the README. A dashboard screenshot would do.
- Then submit to the default catalog: a pull request to `hacs/default` adding the repo to the
  `integration` list.
- `render_readme` in `hacs.json` is probably ignored by the Marketplace. It's harmless and still used
  by older HACS.
