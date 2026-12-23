# systemMonitor — Architecture (v0.1, built)

The **System** module shows the hub's own Docker containers: their state, health checks, CPU and memory, and their logs, live, in the browser. Think of it as the runtime view of each module.

System context: [`docs/FDS.html`](../../docs/FDS.html) §8.6. Module contract: [root README](../../README.md#module-contract).

## 1. Decisions

| Topic | Decision |
|---|---|
| Scope | Only HSH containers: compose projects whose name starts with `hsh-` (normally just `hsh-hub`). Grouped by the `hsh.module` label each module's `compose.yaml` sets; containers without it go under their project, so the proxy and hub show as *Hub*. |
| Control | View for everyone. **Restart** needs a household PIN and is audited in the hub. Nothing else (no stop, start, exec, create). |
| Logs | Read straight from Docker on demand. No copy is kept, so what you see is what Docker retains (each service rotates at 5 MB × 3 files). |
| Live follow | The browser polls every 2 s for lines newer than the last one it has (a nanosecond cursor). No long-held connections, so it works through Caddy and gunicorn threads stay free. |
| Stats | A background sampler records CPU %, memory, state, health and restart count for every HSH container every 30 s. Kept 48 h in SQLite for charts and alert rules. |
| Alerts | On the hub dashboard: unhealthy, restart loops, unexpected exits, and Docker unreachable. |
| AI | Read-only tools (status, details, logs, cross-container search). Log text goes to the AI client that asks for it; per-device access is set in AI Access as for any module. |

## 2. Docker access: a filtered socket

Reading other containers needs the Docker API. Raw access to `/var/run/docker.sock` is equivalent to root on the host, so the web app never gets it.

```
browser ──► Caddy /system/* ──► system:5000 (Flask)        hsh_net
                                    │
                                    ▼  http://dockerproxy:2375        sys_internal (internal: true)
                               dockerproxy (HAProxy, our rule file)
                                    │  /var/run/docker.sock (read-only mount)
                                    ▼
                                 Docker engine
```

- `dockerproxy` uses the `tecnativa/docker-socket-proxy` image with **our own** rule file, [`socket-proxy/haproxy.cfg.template`](socket-proxy/haproxy.cfg.template), mounted over the image's. The stock env switches can't allow restart without also allowing `POST` to every container endpoint (which includes `exec` and `create`), so we don't use them.
- Allowed, everything else is `403`:

  | Method | Path |
  |---|---|
  | GET | `/_ping`, `/version` |
  | GET | `/containers/json` |
  | GET | `/containers/<id>/json`, `/containers/<id>/logs`, `/containers/<id>/stats` |
  | POST | `/containers/<id>/restart` |

- `dockerproxy` is only on `sys_internal`, a Docker network marked `internal`. Other modules (on `hsh_net`) and the LAN can't reach it.
- The proxy can't filter by label, so the app enforces the HSH-only scope: every container route resolves the name against the `hsh-` project list first, and refuses anything else with 404.

## 3. Components

| File | Responsibility |
|---|---|
| `app/__init__.py` | `MANIFEST`, app factory, SQLite + migrations, hub helpers (PIN verify, audit), starts the sampler |
| `app/docker.py` | Small Docker API client over HTTP (via the proxy). Pure helpers: log frame demultiplexing, timestamp → nanoseconds, log level detection, CPU/memory maths, HSH filtering. |
| `app/sampler.py` | Background thread every 30 s: list, inspect and stats for each HSH container; writes `samples`; keeps an in-memory snapshot; prunes after 48 h. `peek()` returns the snapshot without contacting Docker. |
| `app/rules.py` | Alert rules over the snapshot and recent samples |
| `app/views.py` | Pages, JSON API, module contract |
| `app/tools/` | AI tools, one per file (shared registry in `__init__.py`) |
| `app/static/system.js` | Log viewer: tail size, stream filter, text filter, follow, wrap, download |
| `socket-proxy/haproxy.cfg.template` | The Docker API allow-list |

## 4. Pages and API

| Route | What |
|---|---|
| `GET /` | Overview: stacks → containers with state, health, uptime, restarts, CPU, memory and a 1 h CPU sparkline. Refreshes every 10 s. |
| `GET /c/<name>` | One container: summary, **Restart** (PIN), and tabs **Logs** (live viewer) and **Health & stats** (24 h CPU and memory charts, recent health-check results). |
| `GET /api/containers` | Live list (state and health from Docker, CPU and memory from the latest sample) |
| `GET /api/containers/<name>/logs` | `?tail=200..5000&since=<cursor>&stream=all\|stdout\|stderr` → `{lines:[{ns,ts,stream,level,text}], cursor}` |
| `GET /api/containers/<name>/logs.txt` | Everything Docker retains, as a download |
| `POST /api/containers/<name>/restart` | `{pin}` → verify with hub → restart (10 s stop timeout) → audit |

Restarting the hub's proxy or this module cuts the connection that asked for it; the page says so and reloads after a few seconds.

## 5. Module contract

All four contract endpoints read `Sampler.peek()` and never call Docker or the hub, so the hub's poll stays fast (see the mcpGateway fix: polled endpoints must not call out).

- **Health:** `ok` after a successful sample in the last 3 intervals; `degraded` if Docker is unreachable or sampling is stale.
- **Widget** (`status`): Containers running (n/total), Health (all healthy / n unhealthy), CPU total, Memory total.
- **Alerts:**

  | Level | When |
  |---|---|
  | crit | A container's health check reports `unhealthy` |
  | crit | A container is `restarting`, or exited/dead with an exit code other than 0 or 143, or was OOM-killed |
  | warn | 2 or more restarts in the last 15 min, the latest under 5 min ago. Replacing or manually starting a container starts the count again. |
  | warn | Docker unreachable from the sampler |

  `docker compose stop` exits with 0 or 143 and `down` removes the container, so planned stops don't alert.

## 6. Data

`data/system.db` (WAL):

| Table | Columns |
|---|---|
| `samples` | `ts, name, project, service, state, health, cpu_pct, mem_bytes, mem_limit, restarts, exit_code` |
| `schema_migrations` | applied migration files |

Timestamps are local ISO strings (container `TZ`), like every module. Docker's log timestamps are UTC; they're converted to local time for display, and the raw value is kept as an integer nanosecond cursor for follow.

## 7. AI tools

| Tool | Tier | What |
|---|---|---|
| `list_containers` | read | Every HSH container with state, health, uptime, restarts, CPU and memory |
| `container_details` | read | One container: image, start time, exit code, recent health-check output, 1 h / 24 h CPU and memory summary |
| `get_logs` | read | Recent lines from one container: `tail` (≤500), `since_minutes`, `contains`, `level` (warn+/error) |
| `search_logs` | read | Search every HSH container's recent logs for text (case-insensitive), newest first |

No write or protected tools in v0.1; restarting stays a person's action in the UI.

## 8. Security notes

- The web app has no Docker socket and no extra Linux capabilities; the proxy's rule file is the whole permission set.
- The socket is mounted read-only into the proxy (this stops it being replaced, not API writes; the rule file does that).
- Restart is PIN-gated, audited as `system: restart <name>`, and limited to HSH containers by the app.
- Log text can contain device names and IP addresses. It stays on the LAN unless an AI client with read access to `system` asks for it.

## 9. Limits

- Docker Desktop (Windows) and Docker Engine (Linux) both expose `/var/run/docker.sock` to containers, so the same compose file works on both.
- CPU % is of the whole machine: all cores busy = 100 %. (`docker stats` shows 100 % per core instead.)
- Log history is whatever Docker keeps; after rotation, older lines are gone.
