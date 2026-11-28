# Changelog — moduleTemplate

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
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
