"""MCP tool registry: one file per tool, discovered automatically.

Every other .py file in this package that doesn't start with "_" is a tool. It must define:

    TOOL = {
        "description": "What it does, written for an AI reader.",
        "tier": "read" | "write" | "protected",
        "input_schema": {"type": "object", "properties": {...}, "required": [...]},
        # "name" is optional and defaults to the file name.
    }

    def run(args: dict, ctx) -> dict | list:
        ...   # raise ToolError("message") for expected failures

ctx: conn (sqlite3), now (datetime), client, owner, approved_by, app.

Endpoints (internal network only; the gateway calls them over hsh_net):
    GET  /api/tools          -> [{name, description, tier, input_schema}]
    POST /api/tools/<name>   {args, context} -> {result} | {error}

This file is module-agnostic: copy it unchanged into new modules.
"""
from __future__ import annotations

import importlib
import logging
import pkgutil
import re
from types import SimpleNamespace

from flask import Blueprint, abort, jsonify, request

log = logging.getLogger(__name__)
TIERS = ("read", "write", "protected")
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,48}$")
_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


class ToolError(Exception):
    """Expected failure: returned to the AI as an error message (HTTP 400 unless status given)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def discover() -> dict:
    """Import every tool file in this package. Returns {name: (meta, run)}."""
    tools = {}
    for info in pkgutil.iter_modules(__path__):
        if info.name.startswith("_"):
            continue
        mod = importlib.import_module(f"{__name__}.{info.name}")
        meta, run = getattr(mod, "TOOL", None), getattr(mod, "run", None)
        if not isinstance(meta, dict) or not callable(run):
            log.warning("tool file %s skipped: needs TOOL dict and run()", info.name)
            continue
        meta = {"name": info.name, **meta}
        if not NAME_RE.match(meta["name"]) or meta.get("tier") not in TIERS or not meta.get("description"):
            log.warning("tool file %s skipped: invalid name, tier or description", info.name)
            continue
        meta.setdefault("input_schema", {"type": "object", "properties": {}})
        tools[meta["name"]] = (meta, run)
    return tools


def validate(schema: dict, args) -> str | None:
    """Small JSON-Schema subset: object, required, property type/enum/min/max/maxLength. Returns an error or None."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    props = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in args or args[key] is None:
            return f"missing required argument '{key}'"
    for key, value in args.items():
        spec = props.get(key)
        if spec is None:
            if schema.get("additionalProperties") is False:
                return f"unknown argument '{key}'"
            continue
        if value is None:
            continue
        expected = _TYPES.get(spec.get("type"))
        if expected and (not isinstance(value, expected) or (spec.get("type") in ("integer", "number") and isinstance(value, bool))):
            return f"argument '{key}' must be {spec['type']}"
        if "enum" in spec and value not in spec["enum"]:
            return f"argument '{key}' must be one of {spec['enum']}"
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in spec and value < spec["minimum"]:
                return f"argument '{key}' must be >= {spec['minimum']}"
            if "maximum" in spec and value > spec["maximum"]:
                return f"argument '{key}' must be <= {spec['maximum']}"
        if isinstance(value, str) and "maxLength" in spec and len(value) > spec["maxLength"]:
            return f"argument '{key}' is longer than {spec['maxLength']} characters"
    return None


def register(app, make_ctx) -> dict:
    """Add the tool endpoints to a Flask app. make_ctx(context_dict) -> namespace with conn, now, ...."""
    tools = discover()
    bp = Blueprint("tools", __name__)

    @bp.before_request
    def internal_only():
        # Requests through Caddy always carry X-Forwarded-For; the gateway calls us directly.
        if request.headers.get("X-Forwarded-For"):
            abort(404)

    @bp.get("/api/tools")
    def list_tools():
        return jsonify([{k: meta[k] for k in ("name", "description", "tier", "input_schema")}
                        for meta, _ in tools.values()])

    @bp.post("/api/tools/<name>")
    def call_tool(name):
        if name not in tools:
            return jsonify(error=f"unknown tool '{name}'"), 404
        meta, run = tools[name]
        body = request.get_json(silent=True) or {}
        args = body.get("args") or {}
        problem = validate(meta["input_schema"], args)
        if problem:
            return jsonify(error=problem), 400
        context = body.get("context") or {}
        if meta["tier"] == "protected" and not context.get("approved_by"):
            return jsonify(error="protected tool requires an approval (approved_by)"), 403
        ctx = make_ctx(context)
        try:
            return jsonify(result=run(args, ctx))
        except ToolError as exc:
            return jsonify(error=str(exc)), exc.status

    app.register_blueprint(bp)
    app.extensions["hsh_tools"] = tools
    log.info("Registered %d tools: %s", len(tools), ", ".join(sorted(tools)))
    return tools


def context(conn, now, ctx: dict, app=None) -> SimpleNamespace:
    return SimpleNamespace(conn=conn, now=now, app=app,
                           client=str(ctx.get("client") or "unknown")[:80],
                           owner=ctx.get("owner"), approved_by=ctx.get("approved_by"))
