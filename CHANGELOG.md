# Changelog — Hub (repo root)

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed (breaking)
- 2026-12-23: **One command starts everything.** The root `compose.yaml` includes every registered module, so the hub and modules are now one Compose project (`hsh-hub`) that creates `hsh_net` itself. Each module keeps its own `compose.yaml`, `.env` and `data/`. Existing installs: remove the old containers once (see *Moving from separate stacks* in the README).

### Added
- 2026-12-23: **Wallpapers and light/dark work together.** While a wallpaper is showing, pages use the dark colors whatever the light/dark choice is; the choice is kept and applies again on *Plain*. `theme.js` sets the glass look before first paint (`HSH.theme.wall`).
- 2026-12-23: A module page with its own scene opts out of wallpapers with `<html data-scene="own">`. The Reading Nook and Our Life do.
- 2026-12-23: The dashboard header fits four buttons on narrow phones (the home mark is hidden below 460 px).
- 2026-12-23: **Auto / Light / Dark** button on the dashboard, remembered per device and shared by every module. New kit script `theme.js` (`HSH.theme`) sets `data-theme` on `<html>`; `hsh.css` uses that instead of `prefers-color-scheme`, so a page that doesn't load it is always light. Icons `sun`, `moon`, `auto`.
- 2026-12-23: Dashboard header fits a phone, and module icons are lighter in dark mode.
- 2026-12-23: **Storage on the Admin page:** space used and free per drive, and each module's share. Modules report it through the new optional `GET /api/admin`, which can also add links there. The hub reads it only when the Admin page opens. Tests in `hub/tests/`.
- 2026-12-23: **Our Life (ourLife)** registered: `modules.yaml` entry (`life`) and `proxy/routes/life.caddy` (blocks `/api/tools*` and `/api/admin`). Kit icon `album`.
- 2026-12-23: `002_member_ids.sql`: a new member never gets a deleted member's id, so they can't inherit that person's pages in a module. Existing members and PINs are unchanged.
- 2026-12-23: **The Reading Nook (readingNook)** registered: `modules.yaml` entry (`nook`) and `proxy/routes/nook.caddy` (with the `@tools` block). Kit icon `book`.
- 2026-11-28: **Wallpapers.** A wallpaper button on the dashboard opens a picker with live previews; the choice and panel transparency are saved per device (browser). With a wallpaper, the header, cards, tiles, tabs and buttons become dark glass (default 40% transparent, i.e. 60% opaque) on every page that uses the kit's look, hub and modules alike, through kit colour tokens; dialogs, toasts and the log viewer stay solid.
  - `kit/hsh-wallpaper.js` (loaded by `hsh.js`; `HSH.wallpaper`), one file per wallpaper in `kit/wallpapers/`: **Geometric** (animated neon fractal whirls on black) and **Midnight** (still).
  - Animation is capped at 30 fps, pauses in hidden tabs, uses at most 1.5x pixel density, and draws one still frame when the device prefers reduced motion.
  - `GET /api/appearance` lists wallpapers and the household default (`HSH_WALLPAPER`, `HSH_PANEL_TRANSPARENCY` in `.env`). `HSH.modal` is now exported from `hsh.js`. Icon `image`.
- 2026-11-28: **Module placement.** `modules.yaml` entries take `placement: dashboard` (default) or `admin`. Admin modules get no dashboard tile; they're listed under a new **Admin tools** section on the Admin page (with their widget stats), and the Modules table marks them *Admin only*. Their alerts still appear on the dashboard. System (`system`) is now `placement: admin`.
- 2026-11-28: **System (systemMonitor)** registered: `modules.yaml` entry and `proxy/routes/system.caddy` (with the `@tools` block). Kit icon `server`.
- 2026-11-28: **AI Access (mcpGateway)** registered: a `modules.yaml` entry and `proxy/routes/mcp.caddy`. Kit icon `bot`.
- 2026-11-28: Module contract gains optional `GET /api/tools` and `POST /api/tools/<name>` for AI tools. `network.caddy` and `template.caddy` block `/api/tools*` from the LAN, so only the gateway (over `hsh_net`) can call them.

### Changed (breaking)
- 2026-11-28: **PINs are exactly 4 digits** (were 4–6). The PIN pad (`HSH.requestPin`) shows four dots and submits by itself on the 4th digit; Enter and the check button are no longer needed. The hub rejects other lengths when verifying, creating or changing a PIN. Existing PINs longer than 4 digits would stop working: change them first.
- 2026-11-28: **Repo layout:** the hub moved from `homeHub/` to the repo root (`compose.yaml`, `hub/`, `proxy/`, `data/`, `.env`), and the modules moved into `modules/` (`modules/networkMonitor`, `modules/mcpGateway`, `modules/moduleTemplate`). Compose project names, the `hsh_net` network, container names and routes are unchanged. Run `docker compose down` in each stack before moving folders. The hub's README merged into the root README, and its `.gitignore` into the root one.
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
- 2026-11-28: Module polling has one deadline per round (module timeout + 1 s). A stopped module's container name can take 4–8 s to fail DNS, which the per-request timeout doesn't cover; that stalled the dashboard and `/api/modules` for every caller. Late modules now show as offline (`Timeout`) for that round.
- 2026-11-28: `modules.yaml`: the reference `template` module is `enabled: false` by default (set it to `true` while running it).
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
