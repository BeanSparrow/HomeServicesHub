# Hub (repo root) — Architecture

The entry point, landing dashboard and shared services for Home Services Hub.
For the system-wide design, see [`docs/FDS.html`](docs/FDS.html). Modules live in [`modules/`](modules/).

## Containers

| Service | Image | Role |
|---|---|---|
| `proxy` | `caddy:2-alpine` | The only exposed port (`HSH_PORT`, default 80). Routes `/<module>/*` to module containers, sends everything else to the hub, and returns 404 for `/api/internal/*`. |
| `hub` | built from `hub/` | Flask + gunicorn (1 worker, 8 threads). Runs the dashboard, admin, registry, PIN service and audit log, and serves the UI kit at `/kit/`. |

Both services join the Docker network `hsh_net`. The root `compose.yaml` also **includes** each module's `compose.yaml`, so everything is one Compose project, `hsh-hub`. Paths and `.env` files are read from each module's own folder. The module files use the same project name, so running Compose inside a module's folder acts on the same containers instead of making a second copy.

## Request flow

```
Browser ──► Caddy :80 ──┬─ /<id>/*        ──► <module>:5000   (prefix stripped, X-Forwarded-Prefix set)
                        ├─ /api/internal/* ──► 404
                        └─ everything else ──► hub:5000
Hub ──(every ≤10 s, on demand)──► each module /api/health, /api/manifest, /api/widget, /api/alerts
Module ──► hub:5000/api/internal/pin/verify | /audit | /users   (internal network only)
```

## Code map (`hub/app/`)

| File | Responsibility |
|---|---|
| `__init__.py` | App factory, ProxyFix, blueprints, `/kit/` route |
| `config.py` | Environment config. Generates and stores `secret_key` in `/data` on first run. |
| `db.py` | SQLite connection per request, numbered SQL migrations, `audit()` helper |
| `registry.py` | Reads `modules.yaml`, polls modules in parallel (2 s request timeout, one deadline of timeout + 1 s per round so slow DNS for a stopped module can't stall it, 10 s cache), and sanitises everything modules return. Each module's `placement` (`dashboard` or `admin`) decides whether it gets a dashboard tile or an entry under Admin → Admin tools; alerts from both show on the dashboard. `admin_info()` reads each online module's optional `/api/admin` when the Admin page opens. |
| `pins.py` | Member CRUD, PIN hashing (werkzeug scrypt), PINs exactly 4 digits and unique, lockout (5 failures → 60 s per client) |
| `views.py` | Dashboard page, `dashboard_data()`, PWA manifest |
| `api.py` | Public `/api/*` (incl. `/api/appearance`: wallpaper list + household default) and internal `/api/internal/*` endpoints |
| `admin.py` | Setup, unlock, lock, members, storage, activity log. Admin sessions use a 10-minute sliding window. |
| `templates/`, `static/` | Hub-only pages and dashboard JS/CSS |
| `../kit/` | Shared UI kit (`hsh.css`, `hsh.js`, `theme.js`, `hsh-chart.js`, `hsh-wallpaper.js`, `wallpapers/` one file per wallpaper, `icons.svg`, `app-icon.svg`) |

## Data

`data/` (repo root) is mounted at `/data`:

- `hub.db`
  - `users(id, name, color, pin_hash, created_at)`
  - `audit_log(id, ts, user, module, action, detail)`
  - `schema_migrations`
- `secret_key`: Flask session key, used only if `SECRET_KEY` is not set.

## Key decisions

- **No login. PINs are for protected actions and attribution only.** The system is LAN-only. PINs guard against guests and accidents, not attackers.
- **The hub renders widgets from JSON**, never module HTML, so all widgets look the same and a module can't inject markup. Module text is length-capped and inserted with `textContent`.
- **One gunicorn worker.** The registry cache and PIN lockout live in memory. This is fine for a household. Move them to SQLite if that ever changes.
- **Tiles appear only when a module is healthy.** Offline modules show only in Admin.
- **The kit is served by the hub** so every module shares one look without a build step.

## Limits / future

- HTTP only on the LAN. HTTPS through Caddy's internal CA is deferred (FDS open item 4).
- Alerts show on the dashboard only. Push notifications are deferred.
