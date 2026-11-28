# homeHub

Landing page, module registry, shared UI kit and household PIN service for Home Services Hub.
Design reference: [`../docs/FDS.html`](../docs/FDS.html).

```
homeHub/
├─ compose.yaml          proxy (Caddy) + hub; creates the shared "hsh_net" network
├─ .env.example          copy to .env
├─ proxy/
│  ├─ Caddyfile          LAN entry point on :80; blocks /api/internal/*
│  └─ routes/<id>.caddy  one route file per module
└─ hub/
   ├─ app/               Flask app: dashboard, admin, API, registry, PINs
   ├─ kit/               shared UI kit served at /kit/ (hsh.css, hsh.js, icons.svg)
   ├─ config/modules.yaml  modules the hub polls (mounted, edit without rebuild)
   └─ migrations/        numbered SQL files, applied at startup
```

## Run (Docker Desktop, from CMD or PowerShell)

```powershell
cd homeHub
copy .env.example .env
docker compose up -d --build
```

Then open <http://localhost> (or `http://localhost:<HSH_PORT>` if you changed the port).
On first visit, go to **Admin** (top-right icon) and create household members and their PINs.

Start the reference module (the hub must already be running, since the module joins `hsh_net`):

```powershell
cd ..\moduleTemplate
docker compose up -d --build
```

Its tile appears on the dashboard within about 30 seconds. Stopping it (`docker compose stop`) removes the tile, and Admin shows it as Offline.

## Adding a module

1. Copy `moduleTemplate/` to a new folder, then change `MANIFEST` in `app/__init__.py` and the service name in `compose.yaml`.
2. Add an entry to `hub/config/modules.yaml` (`id`, internal `url`, public `path`).
3. Copy `proxy/routes/template.caddy` to `proxy/routes/<id>.caddy` and change the path and service name.
4. Reload the proxy: `docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile`
5. Run `docker compose up -d --build` in the module folder.

## Module contract

Every module serves these on internal port 5000:

| Endpoint | Returns |
|---|---|
| `GET /api/health` | `{status: "ok"\|"degraded"\|"down", detail}` |
| `GET /api/manifest` | `{id, name, icon, color, version, description, has_widget}`. `icon` is a symbol id in `kit/icons.svg`. |
| `GET /api/widget` | One of the widget shapes below |
| `GET /api/alerts` | `[{level: "info"\|"warn"\|"crit", text, link}]` |
| `GET /` | The module UI, using `/kit/hsh.css` and `/kit/hsh.js` |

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
| `HSH.requestPin({title, onSubmit})` | Touch PIN pad (keyboard also works) |
| `HSH.protectedAction(...)` | PIN pad plus POST of `{...body, pin}` |
| `HSH.autoRefresh(fn, ms)` | Runs `fn` on a timer; pauses while the tab is hidden |
| `HSH.liveRegion(selector, ms, after)` | Re-fetches the page and swaps in a fresh copy of `selector`. Skips while a dialog is open or the user is typing. |
| `HSH.chart.render(root)` | From `/kit/hsh-chart.js`: draws every `[data-chart]` element (line or bars, outage bands, sparklines). See the header comment for options. |
| `HSH.icon(name)` | Icon element from `icons.svg` |
| `data-hsh-clock="time\|date"` | Live clock text |

## Local run without Docker (optional)

```powershell
cd homeHub\hub
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
$env:HSH_DATA_DIR = "..\data"; .venv\Scripts\python wsgi.py
```
