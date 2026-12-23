# Changelog — mcpGateway

All notable changes to this service. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions: [SemVer](https://semver.org/).

## [Unreleased]
### Changed
- 2026-12-23: Follows the Auto / Light / Dark choice made on the dashboard (loads the kit's `theme.js`).
- 2026-12-23: Started by the root `compose.yaml`, which includes this module's. Its Compose project is now `hsh-hub`; settings and data stay in this folder. Containers from the old project must be removed once (see the root README, *Moving from separate stacks*).

### Fixed
- 2026-11-28: When the hub is unreachable (e.g. restarting), the background refresher retries after 5 s instead of 30 s, so the brief *degraded* status clears quickly.
- 2026-11-28: **Dashboard tile missing / "Degraded".** `/api/health` and `/api/widget` called the hub's `/api/modules`, which polls every module again, including this one, so the two looped until timeouts. Hub-polled endpoints now read the cached state (`Upstream.peek()`), and a background thread refreshes the module list and tool catalog every 30 s (`HSH_UPSTREAM_BACKGROUND=0` turns it off; tests do). The hub request in the refresher waits up to 10 s. Regression test added.

### Changed
- 2026-11-28: Folder moved to `modules/mcpGateway/` (the hub is now the repo root). Doc links and comments updated; compose project, container and data paths inside the folder are unchanged. Run `docker compose down` before moving folders.

### Added
- 2026-11-28: **v0.1 built**:
  - MCP server at `/mcp/rpc` (Streamable HTTP, JSON responses; protocols 2025-06-18, 2025-03-26 and 2024-11-05).
  - Tool aggregation from module contracts.
  - Client registry with pairing codes, hashed keys and per-module grants.
  - Approval queue for protected tools, approved by PIN.
  - Built-in tools `hub__whoami`, `hub__list_modules` and `hub__check_approval`.
  - UI: Approvals, Devices, Tools, Activity.
  - Hub contract: status widget, plus an alert when approvals are pending.
  - Connect scripts `connect.ps1` (Windows PowerShell 5.1+) and `connect.sh` (macOS/Linux), which pair, install Node.js, and configure Claude Desktop (merge plus backup) and Claude Code.
  - 12 unit tests. End-to-end checks through the real `mcp-remote` bridge.
- 2026-11-28: Design v0.1 ([ARCHITECTURE.md](ARCHITECTURE.md)): MCP gateway as its own module, with tool aggregation from module contracts, a client registry with per-module grants, an approval queue for protected tools, and connect scripts for Windows, macOS and Linux.
