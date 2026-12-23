# Home Services Hub (HSH)

A self-hosted, LAN-only household hub. One touch-friendly landing page (built for a wall or desk tablet) links to independent **modules**. Each module runs in its own Docker container and can be started or stopped without affecting the others. One command starts them all.

Stack: Python / Flask, Jinja, vanilla JS and CSS (no build step), SQLite, Docker Compose, Caddy.

The repo root **is the hub**: reverse proxy, dashboard, module registry, household PINs and the shared UI kit. Modules live in [`modules/`](modules/).

```
HomeServicesHub/
├─ compose.yaml          starts everything: proxy (Caddy), hub, and the modules it includes
├─ .env.example          copy to .env
├─ proxy/
│  ├─ Caddyfile          LAN entry point on :80; blocks /api/internal/*
│  └─ routes/<id>.caddy  one route file per module
├─ hub/
│  ├─ app/               Flask app: dashboard, admin, API, registry, PINs
│  ├─ kit/               shared UI kit served at /kit/ (hsh.css, hsh.js, theme.js, icons.svg)
│  ├─ config/modules.yaml  modules the hub polls (mounted, edit without rebuild)
│  └─ migrations/        numbered SQL files, applied at startup
├─ docs/FDS.html         functional design
└─ modules/              one folder per module, each with its own compose.yaml, .env and data/
```

## Services

| Folder | What it is | Status |
|---|---|---|
| [root](ARCHITECTURE.md) (hub) | Reverse proxy (Caddy), dashboard, module registry, household PINs, shared UI kit | Running |
| [`modules/networkMonitor/`](modules/networkMonitor/README.md) | Devices, internet health, speed tests, TP-Link Deco mesh status | Running |
| [`modules/mcpGateway/`](modules/mcpGateway/README.md) | **AI Access:** MCP server so Claude Desktop and Claude Code on the LAN can use module tools, with per-device access and approvals | Running |
| [`modules/systemMonitor/`](modules/systemMonitor/README.md) | **System:** container health, CPU/memory and live logs for every HSH stack, with PIN-protected restart | Running |
| [`modules/readingNook/`](modules/readingNook/README.md) | **The Reading Nook:** a bookshelf of books read, being read and up next, with reviews, cover art and book requests to Discord | Running |
| [`modules/ourLife/`](modules/ourLife/README.md) | **Our Life:** a shared scrapbook. A page a day from each person, sealed until morning, that builds up a Yearbook | New |
| [`modules/moduleTemplate/`](modules/moduleTemplate/README.md) | Copy-to-start reference module (UI, contract, and one AI tool per tier) | Reference |

The hub (this folder) and each module folder have their own `README.md` (how to run it), `ARCHITECTURE.md` (how it works) and `CHANGELOG.md`. The system design is in [`docs/FDS.html`](docs/FDS.html).

## How the pieces connect

```
Browser / tablet ──► Caddy :80 (hub) ──┬─ /network/*  ──► network:5000   (networkMonitor web)
Claude (MCP)    ───►                   ├─ /mcp/*      ──► mcpgateway:5000 (AI Access; MCP at /mcp/rpc)
                                       ├─ /system/*   ──► system:5000 ──► dockerproxy (Docker API allow-list)
                                       ├─ /nook/*     ──► nook:5000      (readingNook)
                                       ├─ /life/*     ──► life:5000      (ourLife)
                                       ├─ /template/* ──► moduletemplate:5000
                                       └─ /           ──► hub:5000 (dashboard, admin, /kit/)
hub ──polls──► each module's /api/health, /api/manifest, /api/widget, /api/alerts
hub Admin page ──► each module's /api/admin (internal only; blocked from the LAN by Caddy)
mcpgateway ──► each module's /api/tools (internal only; blocked from the LAN by Caddy)
modules ──► hub:5000/api/internal/* (PIN verify, audit). Blocked from the LAN by Caddy.
```

The root `compose.yaml` includes each module's own `compose.yaml`, so everything is one Compose project (`hsh-hub`) on one Docker network (`hsh_net`). Settings and data stay in each module's folder.

## Quick start (Docker Desktop, from PowerShell)

1. Create the settings files, from the repo root:

   ```powershell
   copy .env.example .env
   copy modules\networkMonitor\.env.example modules\networkMonitor\.env   # then fill in DECO_HOST and DECO_PASSWORD
   copy modules\mcpGateway\.env.example modules\mcpGateway\.env
   copy modules\systemMonitor\.env.example modules\systemMonitor\.env     # then set TZ
   copy modules\readingNook\.env.example modules\readingNook\.env         # then set NOOK_NAME and TZ
   copy modules\ourLife\.env.example modules\ourLife\.env                 # then set TZ
   ```
2. Don't want one of the modules? Put a `#` in front of its line under `include:` in `compose.yaml`, and set `enabled: false` for it in `hub/config/modules.yaml`.
3. Start everything:

   ```powershell
   docker compose up -d --build
   ```

Open <http://localhost> (or `http://localhost:<HSH_PORT>` if you changed the port). On first visit, go to **Admin** (top-right icon) and create household members and their PINs.

### Everyday commands

Run these from the repo root. Service names: `network` and `network-collector`, `mcpgateway`, `system`, `nook`, `life`, `moduletemplate`.

| Command | What it does |
|---|---|
| `docker compose up -d --build` | Starts or updates everything. If one module fails to build, nothing is changed and what's running keeps running. |
| `docker compose up -d --build nook` | Starts or updates one module |
| `docker compose stop nook` | Stops one module. Its tile disappears, and Admin shows it as Offline. The next full start brings it back. |
| `docker compose logs -f nook` | Follows a module's log |
| `docker compose down` | Stops everything. Data is kept. |

> **Never add `--remove-orphans` inside a module's folder.** Compose may suggest it there, but it would remove the hub and every other module's containers. (Data is kept; `docker compose up -d` from the root brings them back.)

> Before moving or renaming any of these folders, run `docker compose down`. Docker records data folders by full path, so containers left running keep using the old location.

### Light and dark

The button in the dashboard's top bar switches between **Auto** (follows the device), **Light** and **Dark**. Each device remembers its own choice, and it applies to every module. The Reading Nook's lamp, once used, has its own setting. While a [wallpaper](#wallpapers) is showing, the dashboard and the pages that share it stay dark.

### Moving from separate stacks

Until 2026-12-23 each module was its own Compose project. Remove the old containers once, before the first start from the root; data stays in the same folders:

```powershell
foreach ($p in "hsh-network","hsh-mcp","hsh-system","hsh-nook","hsh-life","hsh-template") { docker compose -p $p down }
```

## Adding a module

1. Copy `modules/moduleTemplate/` to a new folder in `modules/`, then change `MANIFEST` in `app/__init__.py`, and the service name and `hsh.module` label in its `compose.yaml`. Service names must be unique across all modules.
2. Add its `compose.yaml` under `include:` in the root `compose.yaml`.
3. Add an entry to `hub/config/modules.yaml` (`id`, internal `url`, public `path`). Add `placement: admin` for a behind-the-scenes module: no dashboard tile, listed under **Admin → Admin tools** instead (its alerts still show on the dashboard).
4. Copy `proxy/routes/template.caddy` to `proxy/routes/<id>.caddy` and change the path and service name. Keep the `@tools` block, which hides the module's AI tool endpoints from the LAN.
5. From the repo root, run `docker compose up -d --build`, then reload the proxy: `docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile`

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
| `GET /api/admin` | *Optional.* `{storage: {used, free, total, note}, links: [{text, path}]}`, sizes in bytes. Fills **Admin → Storage**; `path` is inside the module. The hub reads it only when the Admin page opens. **Internal only:** block it in the route file, as `proxy/routes/life.caddy` does. |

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
| `HSH.theme.get()`, `HSH.theme.set(mode)` | From `/kit/theme.js`: `auto`, `light` or `dark` for this device. Every page loads this script in `<head>`, before `hsh.css` and without `defer`. For a module's own dark colors, use `:root:where([data-theme="dark"]) { … }`, not `prefers-color-scheme`. |
| `HSH.icon(name)` | Icon element from `icons.svg` |
| `data-hsh-clock="time\|date"` | Live clock text |
| `HSH.wallpaper.openPicker()` | From `/kit/hsh-wallpaper.js` (loaded by `hsh.js`): the wallpaper picker. Each device keeps its own choice; with a wallpaper, surfaces become dark glass on every page without its own scene. |

### Wallpapers

Each wallpaper is **one file** in `hub/kit/wallpapers/<id>.js`; adding a file adds a choice in the picker (dashboard → wallpaper button). A file calls `HSH.wallpaper.register({id, name, description, animated, init?, draw})`; see the header of `hub/kit/hsh-wallpaper.js`. The manager handles sizing, a 30 fps cap, pausing in hidden tabs and reduced motion. Built in: **Geometric** (animated neon fractal whirls on black) and **Midnight** (still). The household default for devices that haven't chosen is `HSH_WALLPAPER` / `HSH_PANEL_TRANSPARENCY` in the root `.env`. While a wallpaper is showing, the page uses the dark colors whatever the light/dark choice is. A page that paints its own scene opts out with `<html data-scene="own">` (The Reading Nook and Our Life do).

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
| `data/`, `*.db*` | PIN hashes, activity log, device names, MACs, IPs, history, and every page and photo in Our Life |
| `*secret_key*` | Flask session keys (generated on first run) |
| `**/tools/output/` | Raw Deco captures with real device details (`modules/networkMonitor/tools/output/`) |

AI device keys are stored only as hashes in `modules/mcpGateway/data/mcp.db` (ignored).

Test fixtures and demo data are synthetic.
