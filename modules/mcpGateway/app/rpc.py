"""MCP server endpoint: Streamable HTTP transport, JSON responses (no SSE).

POST /rpc   JSON-RPC 2.0 request(s) -> application/json response (or 202 for notifications)
GET  /rpc   405 (server-initiated streams are not offered; allowed by the spec)

Auth: "Authorization: Bearer hshk_..." (client key from pairing). Unknown/revoked keys get 403.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from types import SimpleNamespace
from urllib.parse import urlparse

from flask import current_app, jsonify, make_response, request

from . import MANIFEST, SERVER_NAME, approvals, get_db, hub, iso, now
from . import tools as builtin_pkg
from .registry import allowed, client_by_key, grants, level_for, touch

log = logging.getLogger(__name__)
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
BUILTIN_MODULE = "hub"
INSTRUCTIONS = (
    "Tools for a household's self-hosted Home Services Hub (LAN only). Tool names are '<module>__<tool>'. "
    "Read tools are safe to call freely. Write tools change household data and are logged with this client's name. "
    "Protected tools never run immediately: they create an approval request that a household member must approve "
    "on the hub; tell the user, then use hub__check_approval with the returned id. Call hub__whoami to see your access."
)

_builtins = builtin_pkg.discover()


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _tool_annotations(tier: str) -> dict:
    return {"readOnlyHint": tier == "read", "destructiveHint": tier == "protected", "openWorldHint": False}


def _text_result(payload, is_error: bool = False) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload, indent=1, default=str, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _log_call(conn, client, tool: str, tier: str | None, status: str, ms: int, error: str | None = None) -> None:
    conn.execute("INSERT INTO calls (ts, client_id, client_name, tool, tier, status, ms, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (iso(now()), client["id"], client["name"], tool, tier, status, ms, (error or "")[:300] or None))
    conn.commit()


def _visible_tools(client, client_grants: dict) -> list[dict]:
    out = []
    for name, (meta, _) in sorted(_builtins.items()):
        out.append({"name": f"{BUILTIN_MODULE}__{name}", "description": meta["description"],
                    "inputSchema": meta["input_schema"], "annotations": _tool_annotations("read")})
    for full, t in sorted(current_app.extensions["upstream"].catalog().items()):
        level = level_for(client, client_grants, t["module"])
        if allowed(level, t["tier"]):
            desc = t["description"]
            if t["tier"] == "protected":
                desc += " [Protected: requires approval by a household member on the hub.]"
            out.append({"name": full, "title": f"{t['module_name']}: {t['name'].replace('_', ' ')}",
                        "description": desc, "inputSchema": t["input_schema"], "annotations": _tool_annotations(t["tier"])})
    return out


def _call_tool(conn, client, client_grants: dict, name: str, args) -> dict:
    started = time.perf_counter()
    elapsed = lambda: round((time.perf_counter() - started) * 1000)
    if not isinstance(args, dict):
        raise RpcError(-32602, "arguments must be an object")

    # ----- built-in hub__* tools -----
    if name.startswith(f"{BUILTIN_MODULE}__"):
        entry = _builtins.get(name.split("__", 1)[1])
        if entry is None:
            raise RpcError(-32602, f"Unknown tool: {name}")
        meta, run = entry
        problem = builtin_pkg.validate(meta["input_schema"], args)
        if problem:
            _log_call(conn, client, name, "read", "error", elapsed(), problem)
            return _text_result(problem, True)
        ctx = SimpleNamespace(conn=conn, now=now(), client=client, grants=client_grants,
                              upstream=current_app.extensions["upstream"], app=current_app)
        try:
            result = run(args, ctx)
        except builtin_pkg.ToolError as exc:
            _log_call(conn, client, name, "read", "error", elapsed(), str(exc))
            return _text_result(str(exc), True)
        _log_call(conn, client, name, "read", "ok", elapsed())
        return _text_result(result)

    # ----- module tools -----
    catalog = current_app.extensions["upstream"].catalog()
    tool = catalog.get(name)
    if tool is None:
        raise RpcError(-32602, f"Unknown tool: {name} (module offline? call tools/list again)")
    level = level_for(client, client_grants, tool["module"])
    if not allowed(level, tool["tier"]):
        msg = (f"Not permitted: client '{client['name']}' has '{level}' access to {tool['module']}, and {name} needs "
               f"'{tool['tier']}'. A household member can change this on the hub (AI Access > Devices).")
        _log_call(conn, client, name, tool["tier"], "denied", elapsed(), msg)
        return _text_result(msg, True)

    if tool["tier"] == "protected":
        aid = approvals.create(conn, client, tool, args, now(), current_app.config["APPROVAL_MINUTES"])
        hub.audit(f"mcp:{client['name']}", "requested approval", f"#{aid} {name} {json.dumps(args)[:200]}")
        _log_call(conn, client, name, "protected", "pending", elapsed())
        return _text_result({
            "status": "approval_required", "approval_id": aid,
            "message": (f"This action needs a household member's approval. Request #{aid} is now pending on the hub "
                        f"(AI Access > Approvals, also shown on the dashboard). It expires in "
                        f"{current_app.config['APPROVAL_MINUTES']} minutes. Tell the user, then call "
                        f"hub__check_approval with approval_id {aid} to get the result."),
        })

    context = {"client": client["name"], "owner": client["owner"]}
    result, error = current_app.extensions["upstream"].call(tool, args, context, current_app.config["CALL_TIMEOUT"])
    _log_call(conn, client, name, tool["tier"], "error" if error else "ok", elapsed(), error)
    if tool["tier"] == "write" and not error:
        hub.audit(f"mcp:{client['name']}", "tool call", f"{name} {json.dumps(args)[:300]}")
    return _text_result(error, True) if error else _text_result(result)


def _handle(conn, client, client_grants: dict, msg: dict, session_id: str):
    """Returns (response_dict | None, extra_headers)."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                "error": {"code": -32600, "message": "Invalid Request"}}, {}
    method, mid, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg:  # notification
        return None, {}
    headers = {}
    try:
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            result = {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "title": "Home Services Hub", "version": MANIFEST["version"]},
                "instructions": INSTRUCTIONS,
            }
            headers["Mcp-Session-Id"] = session_id
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _visible_tools(client, client_grants)}
        elif method == "tools/call":
            if not isinstance(params.get("name"), str):
                raise RpcError(-32602, "params.name is required")
            result = _call_tool(conn, client, client_grants, params["name"], params.get("arguments") or {})
        elif method in ("resources/list", "prompts/list"):
            result = {method.split("/")[0]: []}
        else:
            raise RpcError(-32601, f"Method not found: {method}")
    except RpcError as exc:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": exc.code, "message": str(exc)}}, headers
    except Exception:  # never leak a stack trace to the client
        log.exception("rpc %s failed", method)
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": "Internal error"}}, headers
    return {"jsonrpc": "2.0", "id": mid, "result": result}, headers


def _rpc_error(status: int, message: str, code: int = -32001):
    resp = make_response(jsonify({"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}), status)
    return resp


def register(app):
    @app.route("/rpc", methods=["GET", "DELETE"])
    def rpc_other():
        if request.method == "DELETE":  # session termination: nothing to clean up
            return "", 204
        resp = make_response("This MCP server does not offer a server-to-client stream.", 405)
        resp.headers["Allow"] = "POST"
        return resp

    @app.post("/rpc")
    def rpc():
        # DNS-rebinding protection: browsers send Origin; it must match the host we were reached on.
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).netloc != request.host:
            return _rpc_error(403, "Origin not allowed")

        auth = request.headers.get("Authorization", "")
        key = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        conn = get_db()
        client = client_by_key(conn, key)
        if client is None:
            # 403 (not 401) so MCP bridges don't start an OAuth flow we don't offer.
            return _rpc_error(403, "Unknown or revoked client key. Pair this device on the hub (AI Access > Devices > Add a device) "
                                   "and run the connect script.")
        touch(conn, client["id"], request.remote_addr, now())
        client_grants = grants(conn, client["id"])

        body = request.get_json(silent=True)
        if body is None:
            return _rpc_error(400, "Parse error: body must be JSON", -32700)
        session_id = request.headers.get("Mcp-Session-Id") or uuid.uuid4().hex
        messages = body if isinstance(body, list) else [body]
        responses, headers = [], {}
        for msg in messages:
            reply, extra = _handle(conn, client, client_grants, msg, session_id)
            headers.update(extra)
            if reply is not None:
                responses.append(reply)
        if not responses:
            resp = make_response("", 202)
        else:
            resp = make_response(jsonify(responses if isinstance(body, list) else responses[0]), 200)
        for k, v in headers.items():
            resp.headers[k] = v
        return resp
