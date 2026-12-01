# Before publishing

A temporary checklist. This file is deleted when the repository goes public.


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
