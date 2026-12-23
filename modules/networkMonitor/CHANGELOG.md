# Changelog — networkMonitor

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed
- 2026-12-23: Follows the Auto / Light / Dark choice made on the dashboard (loads the kit's `theme.js`).
- 2026-12-23: Started by the root `compose.yaml`, which includes this module's. Its Compose project is now `hsh-hub`; settings and data stay in this folder. Containers from the old project must be removed once (see the root README, *Moving from separate stacks*).
- 2026-12-23: The two services no longer share one image name; built together, they collided. On the server, the root `.env` adds `compose.prod.yaml` through `COMPOSE_FILE`.

### Added
- 2026-11-28: **AI tools** for the MCP gateway, one file per tool in `web/tools/`:
  - read: `list_devices`, `get_device`, `internet_status`, `mesh_status`, `speedtest_history`, `system_status`
  - write: `update_device`, `mark_all_known`, `run_speedtest`
  - protected: `reboot_mesh`, `forget_device`

  The endpoints are internal only (blocked by Caddy, and the app rejects proxied requests). `web/actions.py` holds the shared UI/tool action logic. 6 tool tests (39 total).

### Changed
- 2026-11-28: Folder moved to `modules/networkMonitor/` (the hub is now the repo root). Doc links and comments updated; compose project, container and data paths inside the folder are unchanged. Run `docker compose down` before moving folders.
- 2026-11-28: The web service's gunicorn timeout is raised to 120 s, so `run_speedtest` can wait for the result.

### Changed (breaking)
- 2026-11-28: Project renamed to **Home Services Hub (HSH)**:
  - Compose project `hsh-network` and image `hsh-network`; joins network `hsh_net`.
  - Env vars `HSH_DATA_DIR` and `HSH_DEV_KIT_DIR`; header `X-HSH-Partial`.

  **Migration:**
  1. Stop the old stack with `docker compose -p hhs-network down` (before the hub's network is removed).
  2. Run `docker compose up -d --build`.

  `data/` is reused as-is.
- 2026-11-28: Removed personal details from docs, fixtures and UI text:
  - ISP named generically, house-specific node names and IPs replaced with examples, location removed.
  - Three real device MACs in `tests/test_collector.py` replaced with synthetic ones.
  - `.gitignore` hardened (`.env.*`, `*.db*`, `*secret_key*`, `oui.csv`).

### Added
- 2026-11-28: **Web UI** (`web/`, served at `/network/`):
  - Pages: Overview, Devices (filters, search, mark all known), Device (edit name, type, owner, notes; traffic; history; PIN-protected forget), Internet (uptime, latency 24 h / 7 d with outage bands, speed tests with history, outages), System (Wi-Fi flags, Deco load, collector jobs, units, recent actions, PIN-protected mesh reboot).
  - Module contract: `status` widget (Internet, Mesh, Devices online, Guest Wi-Fi), alerts (internet down, Deco node down, guest Wi-Fi on or unverified, new devices, collector stale, Deco unreachable), health.
  - The `network` service in `compose.yaml` (gunicorn on `hsh_net`).
  - `tools/seed_demo_db.py` (synthetic demo data).
  - 9 web tests (33 total).
- 2026-11-28: **Collector** (`collector/`, `python -m collector`):
  - Raw Deco adapter with one session, retry-once, login backoff and reboot quiet period.
  - Jobs:
    - `deco_clients` and `deco_nodes` every 30 s (auto-stretches to 60 s)
    - `deco_wlan` every 60 s
    - `deco_perf` every 5 min
    - `internet` every 30 s, with outage tracking (upstream vs local)
    - `lan_scan` every 60 s (arp in prod, ping sweep in dev)
    - `commands` every 2 s (speed test, mesh reboot)
    - nightly `rollup` with 90-day retention
  - Heartbeats in `collector_status`.
  - `--once` and `--check` modes.
- SQLite schema `migrations/001_init.sql` (devices, events, hourly usage, nodes, Wi-Fi state, internet checks, outages, speed tests, commands, daily summaries).
- `Dockerfile` (arp-scan, fping, Ookla CLI, IEEE OUI list), `compose.yaml` (dev) and `compose.prod.yaml` (host networking + ARP).
- 24 unit tests (`tests/`) against a synthetic X55-shaped fixture.
- 2026-11-28: **First live pass on the real X55: 5/5 Deco and internet jobs OK.** ~20 devices, 3 nodes with backhaul bars, guest Wi-Fi off, ~12 s for the whole pass.

### Fixed
- 2026-11-28: A missing LAN-scan tool (`fping`/`arp-scan`) is now a one-line warning instead of a traceback, and `--once` lists it as skipped rather than failed.
- 2026-11-28: Local Windows runs: `TZ` from `.env` silently switched the clock to UTC, which stopped scheduled jobs from firing. `TZ` is no longer imported locally, and scheduler start times are timezone-aware.
- 2026-11-28: `deco_probe.py` no longer blames the password when the Deco drops the connection. Login errors are now classified (dropped / rejected / stalled), and dropped connections retry with backoff (exit code 5). Timing polls retry once after 5 s, and the final summary counts failed timing polls instead of always printing "All calls succeeded".

### Changed
- 2026-11-28: Design switches to a **raw Deco adapter**: the library is used only for the session, and the collector calls `client_list`, `device_list`, `wlan` and `performance` directly on their own schedules (~4 s of Deco time per 30 s cycle vs an 8.4 s median). Backhaul is read from `signal_level` (bars). `client_type` seeds device types. Guest Wi-Fi gets an explicit *unknown* state. No per-node client mapping is available.
- 2026-11-28: Design adds Deco reliability rules from the soak test (median 8.4 s per poll, 1 of 10 dropped, logins throttled after a burst): one long-lived session, one retry per poll, login backoff, degraded health only after about 2 min of failures, auto-stretch to 60 s if the failure rate is high.
- 2026-11-28: Design updated from the first live probe. The Deco runs in Access Point mode behind a ISP router: scan subnet is `192.168.1.0/24`, gateway is `192.168.1.1`, and the main Deco needs a DHCP reservation. The TP-Link ID password works. A poll takes about 10.6 s. Backhaul signal isn't reported.

### Added
- 2026-11-28: `deco_probe.py` gained `--raw` (unparsed endpoint capture with credential redaction) and Access Point mode detection.
- 2026-11-28: `tools/deco_probe.py`, a read-only Deco X55 probe for the M2 spike. It checks login, firmware, mesh nodes, Wi-Fi and guest flags, and clients, has a timing-test mode and JSON export, and was verified against a mocked client. `.env.example` and `.gitignore` added.
- 2026-11-28: Design v0.1 ([ARCHITECTURE.md](ARCHITECTURE.md)). Covers the hybrid Deco API + LAN scan collector, 30 s Deco polling, on-demand speed tests, 90-day retention, guest Wi-Fi verification, and a PIN-protected mesh reboot.
