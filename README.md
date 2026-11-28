# Home Services Hub (HSH)

A self-hosted, LAN-only household hub. One touch-friendly landing page (built for a wall or desk tablet) links to independent **modules**. Each module runs in its own Docker container and can be started or stopped without affecting the others.

Stack: Python / Flask, Jinja, vanilla JS and CSS (no build step), SQLite, Docker Compose, Caddy.

## Services

| Folder | What it is | Status |
|---|---|---|
| [`homeHub/`](homeHub/README.md) | Reverse proxy (Caddy), dashboard, module registry, household PINs, shared UI kit | Running |
| [`networkMonitor/`](networkMonitor/README.md) | Devices, internet health, speed tests, TP-Link Deco mesh status | Running |
| [`moduleTemplate/`](moduleTemplate/README.md) | Copy-to-start reference module | Reference |

Each service folder has its own `README.md` (how to run it), `ARCHITECTURE.md` (how it works) and `CHANGELOG.md`. The system design is in [`docs/FDS.html`](docs/FDS.html).

## How the pieces connect

```
Browser / tablet ──► Caddy :80 (homeHub) ──┬─ /network/*  ──► network:5000   (networkMonitor web)
                                           ├─ /template/* ──► moduletemplate:5000
                                           └─ /           ──► hub:5000 (dashboard, admin, /kit/)
hub ──polls──► each module's /api/health, /api/manifest, /api/widget, /api/alerts
modules ──► hub:5000/api/internal/* (PIN verify, audit). Blocked from the LAN by Caddy.
```

Every service is its own Compose project. `homeHub` creates the shared Docker network `hsh_net`, and modules join it as `external`.

## Quick start (Docker)

```powershell
cd homeHub;        copy .env.example .env; docker compose up -d --build
cd ..\networkMonitor; copy .env.example .env   # then fill in DECO_HOST / DECO_PASSWORD
docker compose up -d --build
```

Open `http://localhost`, then go to **Admin** to create household members and PINs.

## Secrets and personal data

Nothing secret or personal is committed. Each service has a `.gitignore` for the following, plus a root `.gitignore` as a safety net:

| Ignored | Why |
|---|---|
| `.env`, `.env.*` (except `.env.example`) | Deco / TP-Link password, local settings |
| `data/`, `*.db*` | PIN hashes, activity log, device names, MACs, IPs, history |
| `*secret_key*` | Flask session keys (generated on first run) |
| `networkMonitor/tools/output/` | Raw Deco captures with real device details |

Test fixtures and demo data are synthetic.
