# mcpGateway — Architecture (v0.1)

Status: **built** (2026-11-28). Unit-tested, and tested end to end locally:
- the real `mcp-remote` bridge
- both connect scripts, run in a sandbox
- the full approval flow, through the hub and the Network module on demo data

Not yet run in Docker.

Gives AI assistants (Claude Desktop, Claude Code) on the home LAN controlled access to module tools through one **MCP server**.
It's a module like any other: stop its container and all AI access is off.
System context: [`docs/FDS.html`](../../docs/FDS.html) §8.5. Module contract: [root README](../../README.md#module-contract).

## 1. Scope

**In (v1)**
- An MCP server (Streamable HTTP, JSON responses) at `http://<hub>/mcp/rpc`.
- **Tool aggregation:** every running module declares tools in its contract (`GET /api/tools`). The gateway exposes them as `<module>__<tool>`.
- **Client registry:** each AI device is paired once and gets its own key, an owner (household member) and per-module grants.
- **Three tool tiers:** `read`, `write` and `protected`. Protected calls go through an **approval queue**, and a household member approves with a PIN on the tablet or any browser.
- **Connect scripts** for Windows, macOS and Linux. They pair the device, install the bridge prerequisite and write the Claude Desktop and Claude Code config.
- Activity log, plus hub audit entries for every write and protected call.

**Out (for now)**
- Access from outside the LAN, which rules out claude.ai web and mobile connectors (they need public HTTPS).
- Server-initiated messages (SSE). Clients see a new module's tools the next time they list tools, which happens on reconnect.

## 2. Components

```
Claude Desktop ─stdio─► mcp-remote (Node) ─HTTP─┐
Claude Code ───────────── HTTP ─────────────────┤
                                                ▼
                        Caddy :80  /mcp/*  ──► mcpgateway:5000
                                                 ├─ /rpc          MCP JSON-RPC (Bearer client key)
                                                 ├─ /api/pair     one-time pairing code → client key
                                                 ├─ /connect.ps1, /connect.sh   connect scripts
                                                 ├─ UI: Approvals · Clients · Tools · Activity
                                                 └─ data/mcp.db   clients, grants, approvals, calls
                                                     │
              hub:5000 ◄── /api/modules (discovery), /api/internal/pin/verify, /api/internal/audit
         network:5000 ◄── GET /api/tools, POST /api/tools/<name>   (internal network only)
```

## 3. Tool contract (added to every module)

| Endpoint | Purpose |
|---|---|
| `GET /api/tools` | `[{name, description, tier, input_schema}]` |
| `POST /api/tools/<name>` `{args, context}` | Runs the tool and returns `{result}`, or `{error}` with 4xx |

- `tier`: `read` (no side effects), `write` (reversible or low risk), or `protected` (destructive or disruptive).
- `context`: `{client, owner, approved_by}`, set by the gateway for attribution.
- **Internal only.** Caddy returns 404 for `/<module>/api/tools*` from the LAN. As a second check, the module rejects any tools request that came through the proxy (it carries `X-Forwarded-For`). Only the gateway, calling over `hsh_net`, can use these endpoints.

**One file per tool.** Each module has a `tools/` package:

```
web/tools/
├─ __init__.py          registry: auto-discovers sibling files, validates args, Flask routes
├─ list_devices.py      TOOL = {...};  def run(args, ctx): ...
├─ rename_device.py
└─ reboot_mesh.py
```

Each tool file exports `TOOL` (metadata) and `run(args, ctx)`. `ctx` carries the DB connection, the time, the client, the owner and `approved_by`. Adding a tool means adding a file; nothing else is registered by hand.

## 4. Clients, grants and pairing

| Concept | Details |
|---|---|
| **Client** | A name (e.g. "Office PC – Claude Desktop"), an owner (household member), a key (shown once and stored hashed), enabled/disabled, last seen |
| **Grant** | Per client, per module: `none` < `read` < `write` < `protected`. A tool is visible and callable only if the grant is at or above its tier. Default for new clients: `read` on every module. |
| **Unregistered** | No key or a bad key gets **403** on `/rpc`. Nothing works without pairing. |
| **Pairing** | In the gateway UI, **Add device** (PIN) creates a **one-time code**, valid 15 minutes. The connect script exchanges it for the client's key with `POST /api/pair`. Five bad codes from one IP locks pairing for 5 minutes. |

Keys are 32 random bytes, sent as `Authorization: Bearer hshk_…`. Revoking a client (PIN) invalidates its key immediately.

## 5. Approval flow (protected tier)

1. The AI calls a protected tool, e.g. `network__reboot_mesh`.
2. The gateway records a **pending approval** (client, tool, args; expires after 15 minutes) and returns: *"Approval #12 is pending. Ask a household member to approve it on the hub, then call `hub__check_approval` with id 12."*
3. The hub dashboard shows an alert ("1 AI request awaiting approval"), which links to the gateway's Approvals page.
4. A member taps **Approve** and enters their PIN. The gateway verifies it with the hub, runs the tool **immediately**, and stores the result. **Deny** closes the request.
5. `hub__check_approval(12)` returns `pending`, `denied`, `expired` or the tool's result.

The AI never sees or handles a PIN, and destructive actions always need a person.

## 6. MCP protocol surface

Streamable HTTP, without SSE:
- `POST /rpc` accepts JSON-RPC requests and answers with `application/json`.
- `GET /rpc` returns 405 (allowed by the spec when the server doesn't stream).

| Method | Behaviour |
|---|---|
| `initialize` | Negotiates the protocol version (`2025-06-18`, `2025-03-26`, `2024-11-05`). Capabilities: `tools` (no `listChanged`). Issues an `Mcp-Session-Id`. |
| `notifications/initialized` | 202, no body |
| `ping` | `{}` |
| `tools/list` | The client's visible tools: module tools (cached 30 s) plus built-ins |
| `tools/call` | Checks the grant, then forwards (read/write), queues an approval (protected) or runs a built-in. Results come back as text content holding JSON. Tool failures use `isError: true`. |

**Built-in tools** (`app/tools/`, also one file each):

| Tool | Purpose |
|---|---|
| `hub__whoami` | The calling client, its owner and grants |
| `hub__list_modules` | Online modules and their tool counts |
| `hub__check_approval` | Status or result of a protected request |

## 7. Data (`data/mcp.db`)

| Table | Columns |
|---|---|
| `clients` | `id, name, owner, key_hash, key_prefix, enabled, created_at, last_seen, last_ip` |
| `grants` | `client_id, module, level` |
| `pairing_codes` | `code_hash, client_name, owner, created_by, created_at, expires_at, used_at, client_id` |
| `approvals` | `id, client_id, module, tool, args, status, created_at, expires_at, decided_by, decided_at, result` |
| `calls` | `id, ts, client_id, tool, tier, status, ms, error` (90-day retention) |

## 8. Connect scripts

Served by the gateway with the hub address filled in:
- Windows: `irm http://<hub>/mcp/connect.ps1 | iex`
- macOS and Linux: `bash <(curl -fsSL http://<hub>/mcp/connect.sh)`

Each script:
1. Asks for the **pairing code** and a device name (the computer name by default), then pairs and receives the key.
2. Makes sure **Node.js** is installed:
   - Windows: `winget`
   - macOS: Homebrew
   - Linux: prints the install command
3. Writes `mcpServers.home-services-hub` into **Claude Desktop's** `claude_desktop_config.json` (backing it up first). The entry runs `npx -y mcp-remote <url> --allow-http --header Authorization:${HSH_MCP_AUTH}`, with the key in `env` so spaces survive on Windows.
4. If the `claude` CLI is present, registers the server with **Claude Code** too, using native HTTP with no bridge (`claude mcp add --transport http -s user …`).
5. Reminds you to restart Claude Desktop.

## 9. Code map (`app/`)

| File | Responsibility |
|---|---|
| `__init__.py` | App factory, `MANIFEST`, config, migrations, DB connection |
| `rpc.py` | MCP endpoint: auth, Origin check, JSON-RPC dispatch, grant checks, forwarding, approval creation, call log |
| `upstream.py` | Module list from the hub, tool catalog (30 s cache, kept warm by a background thread), forwarding to `<module>/api/tools/<name>`. `peek()` returns the cache without network calls. |
| `registry.py` | Client keys (hashed), grants and levels, pairing codes with rate limiting |
| `approvals.py` | Approval queue: create, expire, decide (approve runs the tool), list |
| `views.py` | UI pages (Approvals, Devices, Tools, Activity), PIN-protected admin actions, contract (`health`, `widget`, `alerts`) |
| `connect.py` | `POST /api/pair` (JSON or `format=env` for bash) and the templated `connect.ps1` / `connect.sh` |
| `hub.py` | Hub calls: PIN verify, audit, member names |
| `tools/` | Built-in `hub__*` tools, one file each, using the same registry file as the modules |
| `scripts/` | Connect script templates (`__HSH_BASE__` is filled in per request) |

In the UI, clients are called **Devices**.

## 9a. No callbacks from hub-polled endpoints

The hub polls `/api/health`, `/api/manifest`, `/api/widget` and `/api/alerts`. These must never call the hub: the hub's `/api/modules` polls every module again, including this one, so a callback loops until timeouts (the tile disappears and the module shows *degraded*). They read `Upstream.peek()`, which a background thread refreshes every 30 s. `tests/test_gateway.py` fails if one of them tries to refresh.

## 10. Security notes

- LAN-only. The gateway adds per-client keys because write tools exist and every call should be attributed to a client.
- Protected tools always need a person (the approval queue). Modules don't trust tool calls from the LAN; they accept them only on the internal network.
- Keys are stored as SHA-256 hashes, and pairing codes are single-use and short-lived.
- Every write and protected call is audited in the hub as `mcp:<client>`; approved protected calls are audited under the approver's name.
