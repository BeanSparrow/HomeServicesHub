# systemMonitor ("System")

A runtime view of the hub's own Docker containers: state, health checks, CPU and memory, and **live logs**, grouped by module. A container can be restarted with a household PIN. How it works: [ARCHITECTURE.md](ARCHITECTURE.md).

## Run

The root `compose.yaml` starts this module with everything else. To start or update just this one, from the repo root:

```powershell
copy modules\systemMonitor\.env.example modules\systemMonitor\.env      # set TZ to your timezone so log times are local
docker compose up -d --build system
```

This starts two containers:
- `system`: the web app, at <http://localhost/system/>
- `dockerproxy`: a filtered Docker API, reachable only by `system`. It mounts `/var/run/docker.sock` read-only and allows only what's listed in [`socket-proxy/haproxy.cfg.template`](socket-proxy/haproxy.cfg.template).

The hub entry (`hub/config/modules.yaml`) and route (`proxy/routes/system.caddy`) are already in place. If you add them yourself, reload Caddy from the repo root: `docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile`.

## Using it

| Page | What you get |
|---|---|
| **Where** | **Admin → Admin tools → System** (no dashboard tile; `placement: admin` in `hub/config/modules.yaml`). Its alerts still show on the dashboard. The page itself isn't PIN-locked; Restart is. |
| **Overview** (`/system/`) | Every HSH container by module: status, health, uptime, automatic restarts, CPU, memory, 1 h CPU sparkline. Refreshes every 10 s. |
| **Container** (tap a row) | **Logs:** last 200–5000 lines, stdout/stderr, level filter (warnings+, errors), text filter, follow (new lines every 2 s; scroll up to pause auto-scroll), wrap, download everything Docker kept. **Health & stats:** 24 h CPU and memory, last health-check results. **Restart** (PIN). |

Admin tools card: containers running, health, total CPU and memory. Alerts: unhealthy, restart loop, unexpected exit, Docker unreachable.

Restarting the hub's `proxy` or this module's own containers drops the page's connection for a few seconds; the page reloads by itself.

## AI tools

One file per tool in `app/tools/`. AI Access exposes them as `system__<tool>`.

| Tool | Tier | |
|---|---|---|
| `list_containers` | read | State, health, uptime, restarts, CPU, memory for every HSH container |
| `container_details` | read | Image, exit code, health-check output, 1 h / 24 h CPU and memory |
| `get_logs` | read | Recent lines from one container, filter by text or level |
| `search_logs` | read | Search all containers' recent logs |

Log lines can include device names and IP addresses; they're only sent to AI devices you've given read access to **System** in AI Access → Devices.

## Configuration (`.env`)

| Variable | Default | |
|---|---|---|
| `TZ` | `Etc/UTC` | Timezone for log times and charts |
| `HSH_SAMPLE_SECONDS` | `30` | Stats sampling interval |
| `HSH_SAMPLE_RETENTION_HOURS` | `48` | How long samples are kept |
| `HSH_PROJECT_PREFIX` | `hsh-` | Compose projects shown (and restartable) |
| `HSH_HOME_URL` | `/` (compose sets `/admin/#tools`) | Where the overview's back button goes |

## Tests

```powershell
..\networkMonitor\.venv\Scripts\python -m unittest discover -s tests -v
```

Docker is faked at the HTTP layer, so the tests need neither Docker nor the hub.

## Local run without Docker (optional)

Needs a reachable socket proxy (`DOCKER_URL`), so it's mostly useful for UI work:

```powershell
$env:HSH_DATA_DIR="C:\temp\sys-demo"; $env:HSH_DEV_KIT_DIR="..\..\hub\kit"; $env:DOCKER_URL="http://localhost:2375"
python wsgi.py    # http://localhost:5004
```
