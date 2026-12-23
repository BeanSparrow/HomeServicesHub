# mcpGateway — AI Access

An MCP server that lets **Claude Desktop** and **Claude Code** on your home network use the hub's module tools. For example: "which devices are new on the network?", "is the internet up?", "name the device at 192.168.1.40 'Office printer'".
Design: [ARCHITECTURE.md](ARCHITECTURE.md).

- **One switch.** Stop this container (`docker compose stop mcpgateway`) and all AI access is off. The next full `docker compose up` starts it again; to keep it off, comment out its line in the root `compose.yaml`.
- **Per-device access.** Each paired device has its own key and per-module access: *No access*, *Read*, *Read + write* or *Everything*.
- **People approve risky actions.** Protected tools (reboot mesh, forget device) wait on the **Approvals** page until a household member approves with their PIN.

## Run

The root `compose.yaml` starts this module with everything else. To start or update just this one, from the repo root:

```powershell
copy modules\mcpGateway\.env.example modules\mcpGateway\.env
docker compose up -d --build mcpgateway
```

Open <http://localhost/mcp/>, or tap the **AI Access** tile on the dashboard. If the hub was already running, reload Caddy so it picks up `proxy/routes/mcp.caddy`:

```powershell
docker compose exec proxy caddy reload --config /etc/caddy/Caddyfile
```

## Connect a computer (repeat per device)

1. On the hub, go to **AI Access → Devices → Add a device**, then choose a name, owner and starting access. Enter your PIN.
2. On the computer you want to connect, open a terminal and run the command shown. The hub fills in its own address:

   **Windows (PowerShell)**
   ```powershell
   irm http://<hub-address>/mcp/connect.ps1 | iex
   ```
   **macOS / Linux (Terminal)**
   ```bash
   bash <(curl -fsSL http://<hub-address>/mcp/connect.sh)
   ```
3. Enter the pairing code when asked. It's valid for 15 minutes and works once.
4. Fully quit and restart Claude Desktop. Then ask: *"What can the home hub do?"*

The script:
- installs **Node.js** if it's missing (with `winget` on Windows or Homebrew on macOS; on Linux it prints the install command), because Claude Desktop reaches the hub through the `mcp-remote` bridge
- adds a `home-services-hub` entry to `claude_desktop_config.json`, after backing up the existing file
- registers the server with **Claude Code** too (user scope, native HTTP), if the `claude` CLI is installed

**Open the hub using its network address** (e.g. `http://192.168.1.50/mcp/`) when creating codes, so the commands work from other computers. If you browse it as `localhost`, set `HSH_PUBLIC_URL` in `.env`.

### Manual setup

| Client | Config |
|---|---|
| Claude Code | `claude mcp add --transport http --scope user home-services-hub http://<hub>/mcp/rpc --header "Authorization: Bearer <key>"` |
| Claude Desktop | `"home-services-hub": {"command": "npx", "args": ["-y", "mcp-remote", "http://<hub>/mcp/rpc", "--allow-http", "--header", "Authorization:${HSH_MCP_AUTH}"], "env": {"HSH_MCP_AUTH": "Bearer <key>"}}` (on Windows use `"command": "cmd"` with `"/c", "npx", …` as the first args) |

Keys come only from pairing. The connect script is the easy way to get one.

### Remove a device

- **On the hub:** AI Access → Devices → **Remove** (PIN). Its key stops working immediately.
- **On the computer:**
  - Delete the `home-services-hub` entry from `claude_desktop_config.json`. That's `%APPDATA%\Claude\` on Windows and `~/Library/Application Support/Claude/` on macOS.
  - For Claude Code, run `claude mcp remove home-services-hub --scope user`.

## Pages

| Page | Purpose |
|---|---|
| **Approvals** | Pending protected requests: **Approve** runs the action immediately, **Deny** closes it. Also shows recent decisions. |
| **Devices** | Add a device (pairing code), set access per module, disable or remove a device |
| **Tools** | Every tool the AI can see, by module, with its tier (read, write or protected) |
| **Activity** | Every AI tool call: device, tool, result, time taken |

Pending approvals also appear as an alert on the hub dashboard.

## Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `HSH_PUBLIC_URL` | (browser address) | Hub address for the connect commands, e.g. `http://192.168.1.50` |
| `HSH_APPROVAL_MINUTES` | `15` | How long a protected request waits |
| `HSH_PAIRING_MINUTES` | `15` | Pairing code lifetime |
| `HSH_TOOL_TIMEOUT_SECONDS` | `100` | Longest tool call (speed tests take 30–60 s) |
| `HSH_CALL_RETENTION_DAYS` | `90` | Activity log retention |

## Adding tools to a module

Drop a file in the module's `tools/` folder (`web/tools/` in networkMonitor, `app/tools/` in moduleTemplate). See `moduleTemplate/app/tools/` for one example per tier. The gateway picks the tool up within 30 seconds; no registration needed.

## Troubleshooting

| Symptom | Fix |
|---|---|
| Claude shows no hub tools | Fully quit Claude Desktop (from the tray or menu bar) and restart it. Check that Node.js is installed (`node -v`). |
| "Unknown or revoked client key" | The device was removed or disabled. Pair it again. |
| Other computers can't reach the hub | Windows Firewall on the hub PC must allow inbound TCP 80, and use the PC's LAN IP rather than `localhost`. |
| A tool is missing | Check the device's access on the Devices page, and whether the module is online (Tools page). |

## Develop / test

```powershell
python -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m unittest discover -s tests -v   # 12 tests, hub and modules mocked
```
