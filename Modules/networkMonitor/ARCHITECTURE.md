# networkMonitor — Architecture (design v0.2)

Status: **collector and web UI built** (2026-11-28). The collector passed one live run against the X55. The UI was tested against demo data and through the hub. Running in Docker Desktop since 2026-11-28. Replaces day-to-day use of the Deco phone app for monitoring.
System context: [`docs/FDS.html`](../../docs/FDS.html) §8.1. Module contract: [root README](../../README.md#module-contract).

## 1. Scope

**v1 (in)**
- Device list with friendly names, owner, type, known/unknown flag, vendor, and first/last seen
- Online/offline history per device
- New or unknown device alerts
- Internet health: latency, packet loss and DNS every 30 s; outage log; uptime %
- Speed tests on demand, with a history log and trend charts
- Mesh node health: status, internet status, backhaul signal bars and uplink parent. Clients per node isn't available from the X55.
- Guest Wi-Fi verification: it must always be **off**, and the dashboard raises a critical alert if it is ever on
- Protected action: **reboot the whole mesh** (PIN + confirm). The Deco API can only reboot every unit together.

**Out (later / not possible)**
- Blocking or unblocking devices: the Deco local API doesn't support it.
- Guest Wi-Fi toggle: not wanted. It's monitored only.
- Who's-home presence: planned for later. The data model already links devices to owners.
- Scheduled speed tests: on demand only, by choice.

## 2. Hardware & API facts (TP-Link Deco X55)

The module uses the unofficial local API library [`tplinkrouterc6u`](https://github.com/AlexandrErohin/TP-Link-Archer-C6U) (`TPLinkDecoClient`), which lists the X55 1.0 as supported.

| Available | Details |
|---|---|
| `get_status()` | Online clients (MAC, IP, hostname, wired or band 2.4/5 GHz host/guest/IoT, down/up speed), Wi-Fi enable flags including **guest** per band, WAN/LAN info |
| `get_mesh_nodes()` | Per unit: name, role, model, IP, MAC, firmware, status, internet status, 2.4/5 GHz signal (dBm), rx/tx rates, parent MAC |
| `reboot()` | Reboots **all** units |
| Not available | Block/unblock, DHCP leases/reservations, which node each client is connected to |

### Verified on this house's hardware (probe, 2026-11-28)

| Finding | Design impact |
|---|---|
| 3 × X55 (hw 1.30, fw 1.2.10 Build 20241105): Living Room (master, `192.168.1.2`), Office, Garage. Wireless backhaul. | The node cards show these three units |
| **Deco is in Access Point mode** behind a **ISP router** (`192.168.1.1`), which handles DHCP and routing. The Deco reports LAN `192.168.68.1` (unused) and no WAN IP. | WAN data comes from our own pings, not the Deco. The scan subnet is `192.168.1.0/24`, not the Deco default. |
| The main Deco's IP is **assigned by router DHCP** | **Reserve `192.168.1.2` for the main Deco on the ISP router**, or the monitor loses it. Do the same for the mini PC later. |
| Login works with the **TP-Link ID password** | `.env` holds a cloud-account credential. Keep `.env` private, and update it if that password changes. |
| Timings: login 1.3–2.0 s, `get_status` 6.2–8.5 s, `get_mesh_nodes` 2.1–2.5 s, `get_firmware` 2.4–3.2 s | Firmware is read hourly, not every poll. |
| **Soak test, 10 polls × 30 s on one session:** median **8.4 s**, max 10.4 s, **1 of 10 dropped** (`RemoteDisconnected`). Deco CPU 9 % at rest. | 30 s polling fits, but a dropped request is normal, not exceptional. |
| Right after the soak test, **two fresh logins in a row were dropped** (`RemoteDisconnected` at login, not a password error) | The Deco's web server seems to throttle or wedge after bursts of logins. **Avoid re-logging in**: keep one session, never log in per poll, and back off on login failures. |
| Backhaul signal: the library's `signal_2g/5g` are empty because it reads `signal_strength`, but the X55 reports **`signal_level`** per band as bars (satellites seen at 3/3 and 3/2; the master reports 0/0). Satellites also report `connection_type` (backhaul bands in use) and a parent. | Node cards show backhaul bars per band and the uplink parent. The bar scale still needs confirming (assume 0–4 until the Deco app comparison). |
| Client records include `client_type` (phone / pc / other), `connection_type` (band2_4 / band5), `wire_type` and `interface` (main / guest / iot). There is **no field for which Deco a client is connected to** (`client_mesh` is just `true`). | `client_type` seeds the device type. A per-node client count isn't available, so it's dropped from the node cards. |
| `get_status` once took **35.8 s**, and in that run its internal Wi-Fi read failed **silently** (flags came back empty) while a direct read of the same endpoint took 0.4 s | Don't rely on `get_status()`. See the Deco adapter below. Guest Wi-Fi state can be *unknown*, and that's not the same as *off*. |
| ~20 Wi-Fi clients, no wired, guest Wi-Fi off. Many generic names ("network device", "wlan0"). several private MACs. | Friendly naming and OUI vendor lookup are essential. There are currently no wired devices. The LAN scan will still catch anything plugged into the ISP router later. |
| Client `down_speed`/`up_speed` are integers (e.g. 8424 / 10220 on an active PC) | Units are unconfirmed (probably KB/s). Verify by comparing against Task Manager during a download. |

**Deco adapter (decided from the raw capture):** the collector uses `tplinkrouterc6u` only for the login, session and encryption (`client.authorize()` / `client.request()`). It calls the endpoints itself and parses the raw JSON, so each read runs on its own schedule and every field is available:

| Endpoint | Every | Measured | Gives |
|---|---|---|---|
| `admin/client?form=client_list` | 30 s | ~2.0 s | Online clients, band, `client_type`, speeds |
| `admin/device?form=device_list` | 30 s | ~2.1 s | Nodes: status, `inet_status`, `signal_level`, parent, firmware |
| `admin/wireless?form=wlan` | 60 s | ~0.4 s | Host, guest and IoT network enable flags |
| `admin/network?form=performance` | 5 min | ~3.3 s | Deco CPU and memory |
| `admin/network?form=wan_ipv4` | not used | | Meaningless in AP mode |

This takes about **4 s of Deco time per 30 s cycle**, against an 8.4 s median through `get_status()`. A failure in one endpoint no longer hides the others. The trade-off is that the module depends on the library's `request()` method and the raw response shapes, so the version is pinned and a parser test runs against a saved capture.

**Guest Wi-Fi verification:**
- `guest.enable == true` on any band → **crit** alert.
- State unknown for more than 10 minutes (Wi-Fi reads keep failing) → **warn** "Guest Wi-Fi state unverified".
- The IoT network flag is tracked too. It's currently off.

**Deco reliability rules (from the soak test):**
- **One login per collector lifetime.** Re-authenticate only when the Deco rejects the session.
- **A dropped request gets one retry after 5 s** before it counts as a failed poll.
- **Login failures back off** 10 s → 30 s → 2 min → 5 min (capped). A dropped connection is never reported as a bad password.
- **Health becomes `degraded` only after 4 consecutive failed polls (~2 min)**, so one-off drops don't flap the dashboard.
- **Poll interval starts at 30 s.** If more than 20 % of polls fail over an hour, the collector stretches to 60 s and shows that on the System page.

Constraints that shape the design:
- **One admin session at a time.** Only the collector talks to the Deco, using one long-lived session. It re-authenticates automatically after being evicted (for example when the app is opened) and logs out on shutdown.
- A full status read can be slow on a busy mesh. Polls never overlap, and poll duration is recorded so Deco load stays visible.
- There's a known firmware stall where login hangs. If that happens, the collector marks the Deco source *degraded* and the module raises an alert saying "reboot main node".

## 3. Containers

One image, two services (same `compose.yaml`):

| Service | Command | Network | Purpose |
|---|---|---|---|
| `network` | gunicorn (web) | `hsh_net` | UI, module contract, user actions. **Never** talks to the Deco directly. |
| `network-collector` | `python -m collector` | bridge (dev) / **host** (prod) | Sole owner of the Deco session. Runs scans, pings and speed tests, and executes queued commands. |

Both mount `./data` and share `network.db` (SQLite WAL: one writer, the collector; the web app reads and writes only small rows).

```
                 ┌──────────────── network-collector ────────────────┐
Deco X55  ◄─────►│ deco_poll 30s │ lan_scan 60s │ internet 30s │ cmds 2s │──► network.db ◄── network (web) ◄── Caddy /network/
LAN hosts ◄─ARP─►│ rollup 03:00  │ speedtest (on demand via command queue) │                       ▲
Internet  ◄─ping─┘                                                                         hub polls /api/*
```

**Command queue:** the web app inserts rows into `commands` (reboot, speedtest). The collector picks them up within about 2 s, runs them and writes the result. The UI polls the command status. This keeps a single Deco session and keeps long tasks out of web requests.

**Prod vs dev**
- **Ubuntu (prod):** the collector uses `network_mode: host` with `NET_RAW` + `NET_ADMIN`, so ARP scanning gives real MACs, including wired devices.
- **Windows Docker Desktop (dev):** bridge mode. ARP can't see the LAN, so the LAN scan falls back to a ping sweep. **Deco API polling works fully in dev** because it's plain HTTP.
- A `compose.prod.yaml` override switches the collector to host mode.

## 4. Collectors

| Job | Interval | Does | Writes |
|---|---|---|---|
| `deco_poll` | 30 s / 60 s / 5 min per endpoint (see Deco adapter), no overlap | Raw `client_list` + `device_list` (30 s), `wlan` (60 s), `performance` (5 min) | Updates `devices`, `device_events` (on change), `node_samples` (every 5 min or on change), `wifi_state` (on change), `usage_hourly` |
| `lan_scan` | 60 s | `arp-scan` on the LAN subnet (prod), or an `fping` sweep (dev) | Marks devices seen and catches devices the Deco list misses |
| `internet_check` | 30 s | 3 ICMP pings each to the gateway (ISP router `192.168.1.1`), `1.1.1.1` and `8.8.8.8`, plus one DNS lookup. If the gateway answers but the external targets don't, the outage is upstream (ISP); if the gateway also fails, it's local. | `internet_checks`. Opens or closes `outages` (down = every external target fails on 2 consecutive checks) |
| `commands` | 2 s | Runs queued `reboot` / `speedtest` commands | `commands`, `speedtests` |
| `rollup` | daily 03:00 | Writes daily summaries, purges detail older than 90 days, refreshes the OUI vendor file monthly | `*_daily` tables |
| heartbeat | every job | Records the last run, success, error and duration for each job | `collector_status` |

**Device identity:** devices are keyed by MAC. Deco data and scan data are merged.
- A device is **online** if it was seen by either source in the last 90 s (3 missed Deco polls).
- A brand-new MAC creates a `new` event and `known = 0`. It stays flagged until someone marks it known in the UI.
- Phones often use **private (randomized) MACs**. These are detected by the locally administered bit and labelled, because one phone may show up as a new device if its MAC changes.

**Network load:** each Deco poll is about 5 small HTTP requests (a few KB). An ARP sweep of `192.168.1.0/24` is about 254 tiny packets per minute. Pings are negligible. Total traffic is well under 1 MB/min.

## 5. Data model (`data/network.db`)

| Table | Key columns | Notes |
|---|---|---|
| `devices` | `mac` PK, `name`, `owner` (member name), `type`, `known`, `notes`, `vendor`, `private_mac`, `hostname`, `last_ip`, `conn` (wired/2g/5g/guest/iot), `online`, `down_kbps`, `up_kbps`, `first_seen`, `last_seen` | Current state plus user metadata |
| `device_events` | `mac`, `ts`, `event` (new/online/offline/ip_change/name_change) | Transitions only, not samples |
| `usage_hourly` | `mac`, `hour`, `avg_down`, `avg_up`, `max_down`, `max_up` | Rolled up from 30 s readings |
| `nodes` | `mac` PK, `name`, `model`, `role`, `ip`, `fw`, `hw`, `parent_mac`, `backhaul_bands` | |
| `node_samples` | `ts`, `mac`, `status`, `inet_status`, `level_2g`, `level_5g` | Backhaul bars. Every 5 min, and on change. |
| `wifi_state` | `ts`, `host_2g`, `host_5g`, `guest_2g`, `guest_5g`, `iot` | Written on change only. `NULL` means unknown. Drives the guest alert. |
| `deco_health` | `ts`, `cpu`, `mem` | Every 5 min |
| `internet_checks` | `ts`, `gw_ms`, `ext_ms`, `loss_pct`, `dns_ms`, `up` | About 2,880 rows/day |
| `outages` | `start`, `end`, `duration_s` | |
| `speedtests` | `ts`, `requested_by`, `down_mbps`, `up_mbps`, `ping_ms`, `jitter_ms`, `server`, `isp`, `status`, `error` | Kept forever (small) |
| `commands` | `id`, `ts`, `type`, `requested_by`, `status` (queued/running/done/failed), `result` | |
| `collector_status` | `job` PK, `last_run`, `last_ok`, `last_error`, `duration_ms` | Feeds `/api/health` |
| `internet_daily`, `device_daily`, `node_daily` | per day | Summaries kept indefinitely |

Retention: detail is kept for **90 days**, then daily summaries only.

## 6. Web UI (tablet-first, under `/network/`)

| Page | Content |
|---|---|
| **Overview** | Internet status with 24 h latency sparkline, a card per Deco node (status, internet, backhaul bars per band, uplink), device counts by band and type, guest Wi-Fi badge (*Off ✓*, red *ON*, or amber *Unverified*), active alerts |
| **Devices** | Filter chips (All, Online, Offline, New, Wired, 2.4 GHz, 5 GHz) and search. Large rows show name, IP, connection and last seen. Tapping a row opens details: rename, owner, type, mark known, notes, event timeline, current and hourly usage |
| **Internet** | Uptime % (24 h / 7 d / 90 d), latency chart, outage log, speed test history (table + trend chart), **Run speed test** button |
| **System** | Collector job status (last run, errors, Deco poll duration), Deco firmware, **Reboot mesh** (PIN + confirm, about 2 min of downtime) |

Charts are drawn with a small SVG helper (`hsh-chart.js`, to be added to the hub kit). No chart library and no build step.

## 7. Module contract

| Endpoint | Output |
|---|---|
| `/api/health` | `ok`; `degraded` if Deco polling has failed for over 2 min or the collector heartbeat is older than 2 min; `down` if the DB is unreadable |
| `/api/widget` | `status` widget showing Internet (latency), Mesh (n of n nodes), Devices (n online), Guest Wi-Fi (Off) |
| `/api/alerts` | **crit:** internet down, node offline, guest Wi-Fi ON. **warn:** n new devices, Deco API unreachable or stalled, collector stale |

## 8. Actions & protection

| Action | Who | Notes |
|---|---|---|
| Rename / set owner / type / notes / mark known | Open | Attributed as "Household" |
| Run speed test | Open | Queued; one at a time |
| Reboot mesh | **PIN** | Confirm dialog, queued command, audited in the hub |
| Forget device (delete history) | **PIN** | Audited |

## 9. Configuration (`.env`)

| Variable | Example | Notes |
|---|---|---|
| `DECO_HOST` | `192.168.1.2` | Main Deco unit (router DHCP reservation required) |
| `DECO_PASSWORD` | — | **TP-Link ID password** (verified). Entered by the owner and never committed. |
| `SCAN_SUBNET` | `192.168.1.0/24` | Required. In AP mode the Deco's own LAN info is wrong. |
| `GATEWAY` | `192.168.1.1` | ISP router, used for local-vs-upstream outage detection |
| `PING_TARGETS` | `1.1.1.1,8.8.8.8` | External targets |
| `DECO_POLL_SECONDS` | `30` | |
| `SPEEDTEST_ACCEPT_LICENSE` | `false` | The owner must set this to `true` to accept the Ookla CLI terms |

## 10. Dependencies

- `tplinkrouterc6u` (pinned): Deco API
- `APScheduler` 3.x: job scheduling with no overlap
- `icmplib`: pings
- System packages: `arp-scan`, `fping`, Ookla `speedtest` CLI
- IEEE OUI list for vendor lookup, downloaded at build time and refreshed monthly

## 10a. Collector code map (`collector/`)

| File | Responsibility |
|---|---|
| `__main__.py` | Entry point: scheduler (APScheduler, 6 threads, no overlap, staggered starts), `--once`, `--check`, SIGTERM → Deco logout |
| `config.py` | Environment and `.env` config. `TZ` is never imported from `.env` on local runs (Windows misreads it). |
| `deco.py` | `DecoSession`: one session with a lock, raw endpoint reads, one retry on drop, login backoff, reboot quiet period |
| `parsers.py` | Pure parsers for raw Deco JSON, arp-scan, fping and the Ookla CLI. Covered by the fixture `tests/fixtures/deco_x55_sample.json`. |
| `store.py` | Merges observations into `devices`, `nodes` and `wifi_state`; records events, offline sweep (with a blind-guard), hourly usage |
| `netcheck.py` | Internet check (icmplib + DNS), `OutageTracker` (opens after 2 down checks; cause upstream or local), LAN scan tools |
| `commands.py` | Command queue (claim, finish, recover after restart), speed test runner |
| `rollup.py` | Daily summaries for internet, devices and nodes, plus the 90-day purge (`new` device events are kept forever) |
| `jobs.py` | `Collector` job methods, heartbeat to `collector_status`, `AdaptiveInterval` (30 s ↔ 60 s) |
| `oui.py` | IEEE OUI vendor lookup. The CSV is downloaded at image build time and refreshed by rebuilding. |

Two collector behaviours to know:
- **Offline sweep guard:** devices are only marked offline if some source (Deco or LAN scan) succeeded within the grace window. If every source is failing, devices keep their last state instead of all flipping to offline.
- **Ping-sweep mode (dev):** it can only refresh devices already known by IP, because ping results carry no MACs. New devices come from the Deco, or from ARP in prod.

## 10b. Web code map (`web/`)

| File | Responsibility |
|---|---|
| `__init__.py` | App factory, `MANIFEST`, ProxyFix (for the `/network` prefix), DB connection, session key in `/data`, optional `HSH_DEV_KIT_DIR` kit serving for local dev |
| `data.py` | Read models plus contract logic: `alerts()`, `health()`, `widget()`, device and node views, uptime that blends raw checks with daily summaries |
| `routes.py` | Pages (`/`, `/devices`, `/devices/<mac>`, `/internet`, `/system`), contract endpoints, JSON actions (`/api/devices/known-all`, `/api/devices/<mac>/forget`, `/api/speedtest`, `/api/reboot`, `/api/commands/<id>`) |
| `hub.py` | Hub internal API: PIN verify, audit, member names (cached 60 s) for the owner picker |
| `filters.py` | Jinja filters (`ago`, `when`, `duration`, `pct`, `ms`, `band`) |
| `actions.py` | Write-side actions (update device, mark known, forget, queue command), shared by UI routes and AI tools |
| `tools/` | AI tools for the MCP gateway, **one file per tool** (`TOOL` metadata + `run(args, ctx)`). `tools/__init__.py` is the module-agnostic registry: auto-discovery, argument validation, and the internal-only `/api/tools` endpoints. |
| `templates/`, `static/network.css` | Tablet-first pages. Shared components (tabs, chips, meters, charts) come from the hub kit. |

UI conventions:
- **Live refresh:** every page swaps in its `#live` region every 30 s with `HSH.liveRegion()`. It skips the swap while a dialog is open or a field inside the region has focus.
- **Actions go through the collector:** the web app never talks to the Deco. Speed tests and reboots are rows in `commands`, which the UI polls with `/api/commands/<id>`.
- **Alert links are relative** (`devices?filter=new`). The hub prefixes them with `/network/`.
- **Guest Wi-Fi states:** `on` (crit, shown even when the data is stale), `off` (only if verified within 10 min), and `unverified` (warn).

## 11. Build plan (M2)

1. ✅ **Spike:** `tools/deco_probe.py`. Password, fields and timings confirmed on the X55.
2. ✅ Collector skeleton, DB and migrations, `internet_check`, heartbeat.
3. ✅ Deco polling (raw adapter), LAN scan, device and node merging, events, command queue, rollup. Alerts are computed by the web contract in step 4.
4. ✅ Web UI: Overview, Devices, Device, plus the widget, alerts and health contract.
5. ✅ Internet page, speed tests, command queue UI, PIN-protected reboot and forget, System page.
4. Web UI: Overview and Devices, plus the widget and alerts contract.
5. Internet page, speed tests, command queue, reboot.
6. Rollups and retention. Host-mode verification on the Ubuntu server (M3).

## 12. Open questions / risks

| # | Item |
|---|---|
| 1 | ~~Which password the X55 accepts.~~ **Resolved:** TP-Link ID password. |
| 2 | 30 s polling load. **Mostly answered:** median 8.4 s per poll, 10 % transient drops. Logins right after a burst were refused. Handled by the reliability rules in §2. A longer soak (1 h+) once the collector exists will confirm it. |
| 6 | Units of client `down_speed`/`up_speed` (probably KB/s). Confirm against a known download. |
| 7 | ~~Backhaul signal not reported.~~ **Resolved:** `signal_level` bars per band. Confirm the bar scale against the Deco app. |
| 9 | Clients can't be mapped to a specific Deco, because the X55 API doesn't expose it. Revisit only if a later firmware adds it. |
| 8 | Future: the ISP router's DHCP table could add wired devices and lease names. It's a separate integration and not v1. |
| 3 | Private MACs may create duplicate "new" devices. May need a "merge devices" action later. |
| 4 | Ookla CLI licence acceptance, or an alternative such as LibreSpeed CLI. |
| 5 | Firmware updates and settings changes still need the Deco app, and opening it evicts the collector briefly. The collector re-authenticates automatically. |
