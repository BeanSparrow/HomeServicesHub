# Changelog — systemMonitor

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed
- 2026-11-28: Shown under **Admin → Admin tools** instead of as a dashboard tile (`placement: admin` in `hub/config/modules.yaml`); alerts still reach the dashboard. The overview's back button goes to Admin (`HSH_HOME_URL`, set to `/admin/#tools` in `compose.yaml`).

## [0.1.0] — 2026-11-28
### Added
- **System module**: runtime view of every HSH container (compose projects starting `hsh-`), grouped by stack.
  - Overview with state, Docker health, uptime, automatic restarts, CPU, memory and a 1 h CPU sparkline.
  - Container page: live log viewer (tail 200–5000, stdout/stderr, level and text filters, follow every 2 s with a nanosecond cursor, wrap, download) and 24 h CPU/memory charts with recent health-check results.
  - PIN-protected **Restart**, audited in the hub.
- Filtered Docker access: `dockerproxy` (tecnativa/docker-socket-proxy) with our own allow-list (`socket-proxy/haproxy.cfg.template`): list, inspect, logs, stats, restart; everything else is 403. It sits on an `internal` network only the web app can reach. Verified: exec, create, stop, kill, delete, images, volumes, networks, info and events are refused.
- Background sampler (30 s, 48 h retention in SQLite). Contract endpoints read its snapshot only, so the hub's poll never waits on Docker.
- Dashboard widget and alerts: unhealthy, restarting, unexpected exit (not 0/143, or OOM), restart loop (2+ in 15 min), Docker unreachable.
- AI tools (read): `list_containers`, `container_details`, `get_logs`, `search_logs`.
- Tests (13) with Docker faked at the HTTP layer.
