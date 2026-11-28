"""JSON API.

Public (through the proxy):
  GET  /api/health       hub health (Docker healthcheck)
  GET  /api/dashboard    dashboard data (online modules, widgets, alerts)
  GET  /api/modules      all registered modules incl. offline (admin/debug)

Internal (blocked by Caddy; modules call http://hub:5000 directly):
  POST /api/internal/pin/verify   {pin, client?, module?, action?} -> {user} | 401 | 429
  POST /api/internal/audit        {user, module, action, detail?} -> 201
  GET  /api/internal/users        [{id, name, color}]
"""
from flask import Blueprint, current_app, jsonify, request

from . import pins, registry
from .db import audit
from .views import dashboard_data

bp = Blueprint("api", __name__, url_prefix="/api")


@bp.get("/health")
def health():
    return jsonify(status="ok")


@bp.get("/dashboard")
def dashboard():
    return jsonify(dashboard_data(force=request.args.get("refresh") == "1"))


@bp.get("/modules")
def modules():
    cfg = current_app.config
    snap = registry.snapshot(cfg["MODULES_FILE"], cfg["REGISTRY_TTL_SECONDS"], cfg["MODULE_TIMEOUT_SECONDS"])
    return jsonify(snap["modules"])


# ---------- internal ----------

@bp.post("/internal/pin/verify")
def pin_verify():
    body = request.get_json(silent=True) or {}
    pin = str(body.get("pin", ""))
    # Modules forward the browser's IP so lockout is per device, not per module.
    client = str(body.get("client") or request.remote_addr or "unknown")[:64]
    user, locked = pins.verify(pin, client)
    if locked:
        return jsonify(error=f"Too many attempts. Try again in {locked}s.", retry_after=locked), 429
    if not user:
        return jsonify(error="Incorrect PIN"), 401
    return jsonify(user=pins.public_user(user))


@bp.post("/internal/audit")
def audit_entry():
    body = request.get_json(silent=True) or {}
    user, module, action = (str(body.get(k, "")).strip()[:80] for k in ("user", "module", "action"))
    if not (user and module and action):
        return jsonify(error="user, module and action are required"), 400
    detail = body.get("detail")
    audit(user, module, action, str(detail)[:500] if detail is not None else None)
    return jsonify(ok=True), 201


@bp.get("/internal/users")
def users():
    return jsonify([pins.public_user(u) for u in pins.list_users()])
