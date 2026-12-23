# Changelog — moduleTemplate

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed
- 2026-12-23: Follows the Auto / Light / Dark choice made on the dashboard (loads the kit's `theme.js`).
- 2026-12-23: Started by the root `compose.yaml`, which includes this module's. Its Compose project is now `hsh-hub`; settings and data stay in this folder. Containers from the old project must be removed once (see the root README, *Moving from separate stacks*).
- 2026-11-28: Folder moved to `modules/moduleTemplate/` (the hub is now the repo root). Doc links and comments updated; compose project, container and data paths inside the folder are unchanged. Run `docker compose down` before moving folders.

### Added
- 2026-11-28: AI tools for the MCP gateway, one file per tool in `app/tools/`, with one example per tier: `get_counter` (read), `tap` (write), `reset_counter` (protected). Includes the shared registry.

### Changed (breaking)
- 2026-11-28: Renamed to Home Services Hub (HSH):
  - Compose project `hsh-template`; network `hsh_net`; env var `HSH_DATA_DIR`; kit files `hsh.css` and `hsh.js`; `HSH.*` JS API.
  - Migration: stop the old stack with `docker compose -p hhs-template down` if it was running.


## [0.1.0] — 2026-11-27
### Added
- Module contract endpoints (`health`, `manifest`, `widget`, `alerts`).
- Standard module page layout using the shared UI kit.
- Tap counter demo with a PIN-protected reset, verified and audited through the hub.
- SQLite with numbered migrations.
