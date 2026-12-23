# moduleTemplate

Reference module for Home Services Hub. **Copy this folder to start a new module.**
It implements the module contract, uses the shared UI kit, and demonstrates a PIN-protected action.
The demo feature is a shared tap counter: tapping is open to everyone, and reset requires a PIN.

## Run

The template is **off** by default: its line in the root `compose.yaml` is commented out, and it's disabled in `hub/config/modules.yaml` so the hub doesn't spend time polling a container that usually isn't running. To run it, uncomment the line, set `enabled:` to `true` (no hub restart needed), then from the repo root:

```powershell
copy modules\moduleTemplate\.env.example modules\moduleTemplate\.env
docker compose up -d --build moduletemplate
```

Put both back when you're done.

Open <http://localhost/template/>. The tile appears on the dashboard within about 30 seconds.

| Command | Effect |
|---|---|
| `docker compose stop moduletemplate` | Tile disappears; Admin shows the module as Offline |
| `docker compose logs -f moduletemplate` | Follow logs |

## Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `TZ` | UTC | Timestamps |
| `HUB_URL` | `http://hub:5000` | Hub internal API |
| `KIT_URL` | `/kit` | Where the browser loads the shared UI kit |

## Creating a new module from this template

1. Copy the folder, e.g. to `modules/homeInventory`.
2. In `app/__init__.py`, edit `MANIFEST` (`id`, `name`, `icon`, `color`).
3. In its `compose.yaml`, rename the service (this becomes the internal DNS name, and must be unique across all modules) and the `hsh.module` label. Leave `name: hsh-hub` as it is.
4. Replace `migrations/001_init.sql` and the demo routes and templates with your own.
5. Register the module in the hub:
   - Add its `compose.yaml` under `include:` in the root `compose.yaml`.
   - Add an entry to `hub/config/modules.yaml`.
   - Add a route file `proxy/routes/<id>.caddy`.
   - From the repo root, run `docker compose up -d --build`, then reload Caddy.
6. Reset `CHANGELOG.md` and update `README.md` and `ARCHITECTURE.md` for the new module.

## Endpoints

| Endpoint | Notes |
|---|---|
| `GET /` | Module UI |
| `GET /api/health`, `/api/manifest`, `/api/widget`, `/api/alerts` | Module contract (see the [root README](../../README.md#module-contract)) |
| `POST /api/tap` | Open action |
| `POST /api/reset` `{pin}` | Protected action: verified by the hub, then audited |
| `GET /api/tools`, `POST /api/tools/<name>` | AI tools for the MCP gateway (internal only) |

## AI tools (one file per tool)

`app/tools/` has one example per tier. Copy one to add a tool:

| File | Tier | Shows |
|---|---|---|
| `get_counter.py` | read | No side effects |
| `tap.py` | write | A change attributed to the AI device (`ctx.client`) |
| `reset_counter.py` | protected | Runs only after a household member approves it on the hub (`ctx.approved_by`) |

Each file defines `TOOL = {"description", "tier", "input_schema"}` and `run(args, ctx)`. Raise `ToolError("message")` for expected failures. `app/tools/__init__.py` is the shared registry: copy it unchanged.
