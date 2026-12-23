# Home Services Hub (HSH)

A self-hosted, LAN-only household hub. One touch-friendly landing page (built for a wall or desk tablet) links to independent **modules**. Each module runs in its own Docker container and can be started or stopped without affecting the others.

Stack: Python / Flask, Jinja, vanilla JS and CSS (no build step), SQLite, Docker Compose, Caddy.

The repo root **is the hub**: reverse proxy, dashboard, module registry, household PINs and the shared UI kit. Modules live in [`modules/`](modules/).

```
HomeServicesHub/
├─ compose.yaml          hub stack: proxy (Caddy) + hub; creates the shared "hsh_net" network
├─ .env.example          copy to .env
├─ proxy/
│  ├─ Caddyfile          LAN entry point on :80; blocks /api/internal/*
│  └─ routes/<id>.caddy  one route file per module
├─ hub/
│  ├─ app/               Flask app: dashboard, admin, API, registry, PINs
│  ├─ kit/               shared UI kit served at /kit/ (hsh.css, hsh.js, icons.svg)
│  ├─ config/modules.yaml  modules the hub polls (mounted, edit without rebuild)
│  └─ migrations/        numbered SQL files, applied at startup
├─ docs/FDS.html         functional design
└─ modules/              one folder per module, each its own Compose project
```

## Services

| Folder | What it is | Status |
|---|---|---|
| [root](ARCHITECTURE.md) (hub) | Reverse proxy (Caddy), dashboard, module registry, household PINs, shared UI kit | Running |
| [`modules/networkMonitor/`](modules/networkMonitor/README.md) | Devices, internet health, speed tests, TP-Link Deco mesh status | Running |
| [`modules/mcpGateway/`](modules/mcpGateway/README.md) | **AI Access:** MCP server so Claude Desktop and Claude Code on the LAN can use module tools, with per-device access and approvals | Running |
| [`modules/systemMonitor/`](modules/systemMonitor/README.md) | **System:** container health, CPU/memory and live logs for every HSH stack, with PIN-protected restart | Running |
| [`modules/readingNook/`](modules/readingNook/README.md) | **The Reading Nook:** a bookshelf of books read, being read and up next, with reviews, cover art and book requests to Discord | Running |
| [`modules/moduleTemplate/`](modules/moduleTemplate/README.md) | Copy-to-start reference module (UI, contract, and one AI tool per tier) | Reference |

The hub (this folder) and each module folder have their own `README.md` (how to run it), `ARCHITECTURE.md` (how it works) and `CHANGELOG.md`. The system design is in [`docs/FDS.html`](docs/FDS.html).

## How the pieces connect

```
Browser / tablet ──► Caddy :80 (hub) ──┬─ /network/*  ──► network:5000   (networkMonitor web)
Claude (MCP)    ───►                   ├─ /mcp/*      ──► mcpgateway:5000 (AI Access; MCP at /mcp/rpc)
                                       ├─ /system/*   ──► system:5000 ──► dockerproxy (Docker API allow-list)
                                       ├─ /nook/*     ──► nook:5000      (readingNook)
                                       ├─ /template/* ──► moduletemplate:5000
                                       └─ /           ──► hub:5000 (dashboard, admin, /kit/)
hub ──polls──► each module's /api/health, /api/manifest, /api/widget, /api/alerts
mcpgateway ──► each module's /api/tools (internal only; blocked from the LAN by Caddy)
modules ──► hub:5000/api/internal/* (PIN verify, audit). Blocked from the LAN by Caddy.
```

Every service is its own Compose project. The hub stack (root) creates the shared Docker network `hsh_net`, and modules join it as `external`.

## Quick start (Docker Desktop, from PowerShell)

Start the hub first, from the repo root:

```powershell
copy .env.example .env; docker compose up -d --build
```

Then each module you want:

```powershell
cd modules\networkMonitor; copy .env.example .env   # then fill in DECO_HOST / DECO_PASSWORD
docker compose up -d --build
cd ..\mcpGateway; copy .env.example .env; docker compose up -d --build   # optional: AI access
cd ..\systemMonitor; copy .env.example .env; docker compose up -d --build   # optional: container health and logs
cd ..\readingNook; copy .env.example .env; docker compose up -d --build     # optional: the bookshelf (set NOOK_NAME in .env)
```

Open <http://localhost> (or `http://localhost:<HSH_PORT>` if you changed the port). On first visit, go to **Admin** (top-right icon) and create household members and their PINs.

The reference module starts the same way (`cd modules\moduleTemplate; docker compose up -d --build`). Its tile appears on the dashboard within about 30 seconds. Stopping it (`docker compose stop`) removes the tile, and Admin shows it as Offline.

> Before moving or renaming any of these folders, run `docker compose down` in each stack. Docker records data folders by full path, so containers left running keep using the old location.

## Adding a module

1. Copy `modules/moduleTemplate/` to a new folder in `modules/`, then change `MANIFEST` in `app/__init__.py` and the service name in `compose.yaml`.
2. Add an entry to `hub/config/modules.yaml` (`id`, internal `url`, public `path`). Add `placement: admin` for a behind-the-scenes module: no dashboard tile, listed under **Admin → Admin tools** instead (its alerts still show on the dashboard).
3. Copy `proxy/routes/template.caddy` to `proxy/routes/<id>.caddy` and change the path and service name. Keep the `@tools` block, which hides the module's AI tool endpoints from the LAN.
4. Reload the proxy from the repo root: `docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile`
5. Run `docker compose up -d --build` in the module folder.

## Module contract

Every module serves these on internal port 5000:

| Endpoint | Returns |
|---|---|
| `GET /api/health` | `{status: "ok"\|"degraded"\|"down", detail}` |
| `GET /api/manifest` | `{id, name, icon, color, version, description, has_widget}`. `icon` is a symbol id in `hub/kit/icons.svg`. |
| `GET /api/widget` | One of the widget shapes below |
| `GET /api/alerts` | `[{level: "info"\|"warn"\|"crit", text, link}]` |
| `GET /` | The module UI, using `/kit/hsh.css` and `/kit/hsh.js` |
| `GET /api/tools`, `POST /api/tools/<name>` | *Optional.* AI tools for the MCP gateway ([`modules/mcpGateway`](modules/mcpGateway/README.md)), one file per tool in the module's `tools/` package. **Internal only:** the module's route file blocks them at Caddy. |

Widget shapes (at most 8 items; the hub renders them):

```json
{"type": "stat",   "items": [{"label": "Devices online", "value": 14, "unit": ""}]}
{"type": "list",   "items": [{"text": "Milk", "meta": "1 left", "state": "warn"}], "empty": "Nothing low"}
{"type": "status", "items": [{"label": "Internet", "state": "ok", "meta": "12 ms"}]}
```

`state` is one of `ok`, `warn`, `crit`, `off`.

## Hub-internal API

These are reached by modules at `http://hub:5000` on the internal Docker network. Caddy blocks them from the LAN.

| Endpoint | Purpose |
|---|---|
| `POST /api/internal/pin/verify` `{pin, client}` | Returns `200 {user}`, `401` for a wrong PIN, or `429` while locked out (5 failures locks for 60 s) |
| `POST /api/internal/audit` `{user, module, action, detail}` | Records a protected action in the Admin activity log |
| `GET /api/internal/users` | `[{id, name, color}]` |

To protect an action in a module, call `HSH.protectedAction({title, url})` in the browser. On the server, verify the PIN with `hub_verify_pin()` and then call `hub_audit()`. The template module shows the full pattern.

## Shared kit (`/kit/hsh.js`)

| Function | What it does |
|---|---|
| `HSH.api(url, {method, body})` | JSON fetch; throws an error with `.status` |
| `HSH.toast(msg, kind)` | Short status message |
| `HSH.confirm({title, text, okText, danger})` | Confirmation dialog |
| `HSH.requestPin({title, onSubmit})` | Touch PIN pad (keyboard also works). PINs are exactly 4 digits; the pad submits by itself on the 4th. |
| `HSH.protectedAction(...)` | PIN pad plus POST of `{...body, pin}` |
| `HSH.autoRefresh(fn, ms)` | Runs `fn` on a timer; pauses while the tab is hidden |
| `HSH.liveRegion(selector, ms, after)` | Re-fetches the page and swaps in a fresh copy of `selector`. Skips while a dialog is open or the user is typing. |
| `HSH.chart.render(root)` | From `/kit/hsh-chart.js`: draws every `[data-chart]` element (line or bars, outage bands, sparklines). See the header comment for options. |
| `HSH.icon(name)` | Icon element from `icons.svg` |
| `data-hsh-clock="time\|date"` | Live clock text |

## Local hub run without Docker (optional)

```powershell
cd hub
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:HSH_DATA_DIR = "..\data"; .venv\Scripts\python wsgi.py
```

## Secrets and personal data

Nothing secret or personal is committed. The root `.gitignore` covers the hub and acts as a safety net for every module; each module also has its own `.gitignore`.

| Ignored | Why |
|---|---|
| `.env`, `.env.*` (except `.env.example`) | Deco / TP-Link password, local settings |
| `data/`, `*.db*` | PIN hashes, activity log, device names, MACs, IPs, history |
| `*secret_key*` | Flask session keys (generated on first run) |
| `**/tools/output/` | Raw Deco captures with real device details (`modules/networkMonitor/tools/output/`) |

AI device keys are stored only as hashes in `modules/mcpGateway/data/mcp.db` (ignored).

Test fixtures and demo data are synthetic.
