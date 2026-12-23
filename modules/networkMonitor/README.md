# networkMonitor

Home network monitoring for Home Services Hub: devices, internet health, speed tests and Deco mesh status.
Design: [ARCHITECTURE.md](ARCHITECTURE.md).

| Part | Status |
|---|---|
| `collector/`: background service that polls the Deco, pings the internet, scans the LAN and runs queued commands | **Built**: unit-tested; one live pass OK on 2026-11-28 |
| `web/`: tablet UI at `/network/` (Overview, Devices, Internet, System) and the hub module contract (dashboard tile, alerts) | **Built**: tested against demo data, including the hub tile and PIN flows |
| `tools/deco_probe.py`: read-only Deco probe | Done |
| `tools/seed_demo_db.py`: synthetic database for UI work | Done |

Running in Docker Desktop (collector + web) since 2026-11-28.

## Pages

| Page | What it shows | Actions |
|---|---|---|
| **Overview** | Internet latency and uptime, devices online, new devices, guest Wi-Fi check, 24 h latency chart, a card per Deco (backhaul bars, uplink) | Tap a card to go to its section |
| **Devices** | All devices with filter chips (online, offline, new, 2.4/5 GHz, private MAC) and search | **Mark all known** |
| **Device** | Status, IP, MAC, vendor, connection, 24 h traffic, history | Rename, set type and owner, notes, mark known; **Forget (PIN)** |
| **Internet** | Uptime 24 h / 7 d / 90 d, latency chart (24 h or 7 d, outages in red), speed test history, outage log | **Run speed test** |
| **System** | Wi-Fi flags (main, guest, IoT), Deco load, collector job health, Deco units and firmware, recent actions | **Reboot mesh (PIN)** |

Pages refresh themselves every 30 s. Protected actions are checked by the hub's PIN service and recorded in the hub's Activity log.

## AI tools (for the MCP gateway)

One file per tool in `web/tools/`. To add a tool, add a file. The gateway (`modules/mcpGateway`) exposes them as `network__<tool>`.

| Tool | Tier | Does |
|---|---|---|
| `list_devices` | read | Devices with filters (status, band, search) |
| `get_device` | read | One device's details, history and 24 h traffic |
| `internet_status` | read | Up/down, latency, uptime 24 h / 7 d / 90 d, outages |
| `mesh_status` | read | Deco units, backhaul bars, Wi-Fi flags (guest check), Deco load |
| `speedtest_history` | read | Recent speed tests |
| `system_status` | read | Collector job health |
| `update_device` | write | Name, type, owner, notes, known |
| `mark_all_known` | write | Mark every new device as known |
| `run_speedtest` | write | Run a speed test and wait for the result |
| `reboot_mesh` | protected | Reboot every Deco (needs approval on the hub) |
| `forget_device` | protected | Delete a device's data (needs approval on the hub) |

The endpoints are internal only. Caddy blocks `/network/api/tools*`, and the app rejects anything that came through the proxy. Write and protected tools share their logic with the UI buttons (`web/actions.py`).

## Configuration (`.env`)

Copy `.env.example` to `.env` and fill in your values. The password never leaves `.env`.

| Variable | Default | Purpose |
|---|---|---|
| `DECO_HOST` | — | Main Deco's IP. Give it a DHCP reservation on your router so it never changes. |
| `DECO_PASSWORD` | — | TP-Link ID password (the one used in the Deco app). Lives only in `.env`. |
| `SCAN_SUBNET` | `192.168.1.0/24` | LAN scan range |
| `GATEWAY` | `192.168.1.1` | ISP router; separates "the ISP is down" from "the house network is down" |
| `PING_TARGETS` | `1.1.1.1,8.8.8.8` | External ping targets |
| `LAN_SCAN_MODE` | `ping` (dev) / `arp` (prod) | Set by the compose files |
| `DECO_POLL_SECONDS` | `30` | Client and node polls. Stretches to 60 automatically if the Deco struggles. |
| `SPEEDTEST_ACCEPT_LICENSE` | `false` | Set `true` to accept the Ookla CLI licence and enable speed tests |
| `RETENTION_DAYS` | `90` | Detail kept before daily summaries only |
| `TZ` | | Container timezone, e.g. `Europe/London` |

## Run

The root `compose.yaml` starts this module with everything else. To start or update just this one, from the repo root:

```powershell
docker compose up -d --build network network-collector     # web UI + collector (ping sweep)
docker compose logs -f network-collector
```

Then open <http://localhost/network/>, or tap the Network tile on the dashboard.

If the hub was already running, reload Caddy so it picks up `proxy/routes/network.caddy`:

```powershell
docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile
```

On the Ubuntu server, the collector uses host networking and ARP scanning. Add this line to the root `.env` there, and the usual `docker compose up -d --build` picks it up:

```
COMPOSE_FILE=compose.yaml:modules/networkMonitor/compose.prod.yaml
```

Verify a build by running every job once and printing the results:

```powershell
docker compose run --rm network-collector python -m collector --once
```

## Develop / test locally (no Docker)

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m unittest discover -s tests -v     # 39 tests, no network needed
.venv\Scripts\python -m collector --check                 # validate .env
.venv\Scripts\python -m collector --once                  # one live pass (logs into the Deco)
```

UI work without Docker or the Deco, using synthetic data (any folder works):

```powershell
.venv\Scripts\python tools\seed_demo_db.py C:\temp\nm-demo
$env:HSH_DATA_DIR="C:\temp\nm-demo"; $env:HSH_DEV_KIT_DIR="..\..\hub\kit"; .venv\Scripts\python wsgi.py
```

The web UI is then at <http://localhost:5002>. `HSH_DEV_KIT_DIR` makes the app serve the hub's UI kit itself, since there's no Caddy in this setup.

Local runs write to `networkMonitor/data/network.db`, which is git-ignored. On Windows the LAN scan is skipped unless `fping` is installed; set `LAN_SCAN_MODE=off` in `.env` for local runs.

## Deco probe

`tools/deco_probe.py` is **read-only**. It logs into the main Deco, times each API call, prints mesh nodes, Wi-Fi and guest flags, and online clients, then logs out.

```powershell
.venv\Scripts\pip install -r tools\requirements.txt
.venv\Scripts\python tools\deco_probe.py
```

| Option | Effect |
|---|---|
| `--save` | Write raw results to `tools/output/*.json` (git-ignored; contains device names and MACs) |
| `--repeat 10 --interval 30` | Timing test: 10 polls, 30 s apart, on one session (~5 min). Dropped polls retry once. |
| `--no-clients` | Hide the client table |
| `--raw` | Also save the unparsed API responses (credentials redacted) |
| `--host 192.168.1.2` | Override `DECO_HOST` |

| Exit code | Meaning |
|---|---|
| 0 | Everything succeeded |
| 1 | Missing config |
| 2 | Deco unreachable |
| 3 | Login rejected (wrong password) |
| 4 | Some calls or timing polls failed |
| 5 | Deco dropped the connection or stalled (not a password problem; wait 10–15 min) |

The Deco allows one admin session. While the collector runs, opening the Deco phone app logs the collector out briefly, and it logs back in automatically.
