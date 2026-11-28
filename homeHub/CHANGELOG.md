# Changelog — homeHub

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed (breaking)
- 2026-11-28: Project renamed to **Home Services Hub (HSH)**. Every `HHS`/`hhs` identifier is now `HSH`/`hsh`:
  - env vars (`HSH_PORT`, `HSH_HOUSEHOLD_NAME`, `HSH_DATA_DIR`, …)
  - Compose project `hsh-hub` and network `hsh_net`
  - kit files `hsh.css`, `hsh.js` and `hsh-chart.js`; the `window.HSH` API; `hsh-*` CSS classes; `data-hsh-clock`
  - The default dashboard title is now "Our Home".

  **Migration:**
  1. Rename `HHS_*` keys in `.env` to `HSH_*`.
  2. Stop the old stack with `docker compose -p hhs-hub down`.
  3. Run `docker compose up -d --build`.

  `data/` is reused as-is.
- 2026-11-28: Hardened `.gitignore` (`.env.*`, `*.db*`, `*secret_key*`). Example files use a neutral timezone.

### Added
- 2026-11-28: The Network module is registered: `config/modules.yaml` entry and `proxy/routes/network.caddy`.
- 2026-11-28: UI kit additions:
  - `hsh-chart.js`: dependency-free SVG line and bar charts with outage bands, sparklines and resize handling.
  - `HSH.liveRegion()`: periodic partial page refresh.
  - CSS for tabs, filter chips, key/value grids and signal meters.

### Fixed
- 2026-11-28: `.hsh-dot` is now `inline-block`, so status dots show inside tables and text.
- 2026-11-28: `hsh.js` no longer overwrites `window.HSH`, so add-ons like `HSH.chart` can load in either order.

## [0.1.0] — 2026-11-27
### Added
- Caddy reverse proxy with per-module route files (`proxy/routes/*.caddy`). `/api/internal/*` is blocked from the LAN.
- Dashboard: clock and date header, alerts strip, live module tiles with `stat`, `list` and `status` widgets, 30 s auto-refresh.
- Module registry (`config/modules.yaml`) with parallel health, manifest, widget and alert polling and output sanitising.
- Household members with per-user PINs (hashed, unique) and a brute-force lockout.
- Internal API for modules: PIN verify, audit log, member list.
- Admin: first-run setup, PIN unlock, module status, member management, activity log.
- Shared UI kit at `/kit/`: tokens, light/dark themes, touch components, PIN pad, confirm dialog, toasts, icon sprite.
- PWA manifest for a fullscreen home-screen shortcut on the tablet.

### Fixed
- Pressing Enter in the PIN pad no longer re-triggers the button that opened it.
