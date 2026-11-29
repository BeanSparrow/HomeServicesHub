"""UI pages, admin actions (household PIN) and the hub module contract."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from urllib.parse import urlparse

from flask import current_app, jsonify, render_template, request

from . import MANIFEST, SERVER_NAME, approvals, get_db, hub, iso, now, registry
from .registry import LEVELS, RegistryError

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}


def public_base() -> str:
    """Base URL of this module as other devices should reach it, e.g. http://192.168.1.50/mcp."""
    root = current_app.config["PUBLIC_URL"] or request.host_url.rstrip("/")
    return f"{root}{request.script_root}"


def base_is_local() -> bool:
    return urlparse(public_base()).hostname in LOCAL_HOSTS


def connect_commands(base: str) -> dict:
    return {
        "windows": f"irm {base}/connect.ps1 | iex",
        "mac_linux": f"bash <(curl -fsSL {base}/connect.sh)",
        "rpc_url": f"{base}/rpc",
    }


def _pin_user():
    body = request.get_json(silent=True) or {}
    user, err = hub.verify_pin(str(body.get("pin", "")))
    if err:
        raise RegistryError(err[0], err[1])
    return user, body


def register(app):
    @app.errorhandler(RegistryError)
    def registry_error(exc):
        return jsonify(error=str(exc)), exc.status

    @app.context_processor
    def inject():
        conn = get_db()
        return {"kit": app.config["KIT_URL"], "module": MANIFEST,
                "pending_count": approvals.pending_count(conn, now())}

    def ago(ts):
        if not ts:
            return "never"
        secs = (now() - datetime.fromisoformat(ts)).total_seconds()
        if secs < 45:
            return "just now"
        if secs < 3600:
            return f"{round(secs / 60)} min ago"
        if secs < 86400:
            return f"{round(secs / 3600)} h ago"
        return f"{round(secs / 86400)} d ago"

    app.jinja_env.filters["ago"] = ago
    app.jinja_env.filters["pretty"] = lambda v: json.dumps(v, indent=1, ensure_ascii=False, default=str)

    # ------------------------------------------------------------------ contract

    @app.get("/api/manifest")
    def manifest():
        return jsonify(MANIFEST)

    @app.get("/api/health")
    def health():
        try:
            get_db().execute("SELECT 1")
        except sqlite3.Error as exc:
            return jsonify(status="down", detail=str(exc)), 503
        # peek(), never refresh(): the hub calls this endpoint, so asking the hub from here loops.
        cache = app.extensions["upstream"].peek()
        if "hub" in cache["errors"]:
            return jsonify(status="degraded", detail="hub module list unavailable")
        return jsonify(status="ok", detail="")

    @app.get("/api/widget")
    def widget():
        conn, t = get_db(), now()
        pending = approvals.pending_count(conn, t)
        clients = conn.execute("SELECT COUNT(*) FROM clients WHERE enabled = 1").fetchone()[0]
        calls = conn.execute("SELECT COUNT(*) FROM calls WHERE ts >= ?", (t.date().isoformat(),)).fetchone()[0]
        tools = len(app.extensions["upstream"].peek()["tools"])  # peek(): polled by the hub, see health()
        return jsonify(type="status", items=[
            {"label": "Approvals waiting", "state": "warn" if pending else "ok", "meta": str(pending)},
            {"label": "Paired devices", "state": "ok" if clients else "off", "meta": str(clients)},
            {"label": "Module tools", "state": "ok" if tools else "off", "meta": str(tools)},
            {"label": "AI calls today", "state": "ok", "meta": str(calls)},
        ])

    @app.get("/api/alerts")
    def alerts():
        pending = approvals.pending_count(get_db(), now())
        if not pending:
            return jsonify([])
        return jsonify([{"level": "warn", "link": "./",
                         "text": f"{pending} AI request{'s' if pending != 1 else ''} waiting for approval"}])

    # ------------------------------------------------------------------ pages

    @app.get("/")
    def approvals_page():
        conn, t = get_db(), now()
        return render_template("approvals.html", active="approvals",
                               pending=approvals.listing(conn, t, pending=True),
                               history=approvals.listing(conn, t, pending=False, limit=20))

    @app.get("/clients")
    def clients_page():
        conn = get_db()
        modules = app.extensions["upstream"].modules()
        return render_template("clients.html", active="clients", clients=registry.list_clients(conn),
                               modules=modules, levels=LEVELS, members=hub.member_names(),
                               base=public_base(), base_local=base_is_local(), server_name=SERVER_NAME)

    @app.get("/tools")
    def tools_page():
        upstream = app.extensions["upstream"]
        cache = upstream.refresh()
        by_module = {}
        for t in sorted(cache["tools"].values(), key=lambda t: (t["module"], t["name"])):
            by_module.setdefault(t["module"], []).append(t)
        from .rpc import _builtins
        return render_template("tools.html", active="tools", modules=cache["modules"], by_module=by_module,
                               builtins=sorted(_builtins.items()), errors=cache["errors"])

    @app.get("/activity")
    def activity_page():
        rows = [dict(r) for r in get_db().execute("SELECT * FROM calls ORDER BY id DESC LIMIT 150")]
        return render_template("activity.html", active="activity", calls=rows)

    # ------------------------------------------------------------------ admin actions (PIN)

    @app.post("/api/clients/pair")
    def create_pairing():
        user, body = _pin_user()
        code, expires = registry.create_pairing_code(
            get_db(), body.get("name"), (body.get("owner") or "").strip()[:40] or None,
            body.get("default_level") or "read", user["name"], now(), app.config["PAIRING_MINUTES"])
        hub.audit(user["name"], "create pairing code", body.get("name") or "unnamed device")
        base = public_base()
        return jsonify(code=code, expires_at=expires, minutes=app.config["PAIRING_MINUTES"],
                       base_local=base_is_local(), commands=connect_commands(base), user=user)

    @app.post("/api/clients/<int:cid>/grants")
    def save_grants(cid):
        user, body = _pin_user()
        conn = get_db()
        client = registry.get_client(conn, cid)
        new = {str(k)[:40]: v for k, v in (body.get("grants") or {}).items()}
        registry.set_grants(conn, cid, new, body.get("default_level"))
        hub.audit(user["name"], "change AI grants", f"{client['name']}: {json.dumps(new)} default={body.get('default_level')}")
        return jsonify(ok=True, user=user)

    @app.post("/api/clients/<int:cid>/enabled")
    def set_enabled(cid):
        user, body = _pin_user()
        conn = get_db()
        client = registry.get_client(conn, cid)
        enabled = bool(body.get("enabled"))
        conn.execute("UPDATE clients SET enabled = ? WHERE id = ?", (int(enabled), cid))
        conn.commit()
        hub.audit(user["name"], "enable AI client" if enabled else "disable AI client", client["name"])
        return jsonify(ok=True, user=user)

    @app.post("/api/clients/<int:cid>/delete")
    def delete_client(cid):
        user, _ = _pin_user()
        conn = get_db()
        client = registry.get_client(conn, cid)
        conn.execute("DELETE FROM clients WHERE id = ?", (cid,))
        conn.execute("UPDATE approvals SET status = 'denied', decided_by = ?, decided_at = ? "
                     "WHERE client_id = ? AND status = 'pending'", (user["name"], iso(now()), cid))
        conn.commit()
        hub.audit(user["name"], "remove AI client", client["name"])
        return jsonify(ok=True, user=user)

    @app.post("/api/approvals/<int:aid>/decide")
    def decide(aid):
        user, body = _pin_user()
        decision = body.get("decision")
        if decision not in ("approve", "deny"):
            raise RegistryError("decision must be approve or deny")
        upstream = app.extensions["upstream"]
        timeout = app.config["CALL_TIMEOUT"]
        result = approvals.decide(get_db(), aid, decision == "approve", user["name"], upstream.refresh(force=True)["tools"],
                                  lambda tool, args, ctx: upstream.call(tool, args, ctx, timeout), now())
        hub.audit(user["name"], f"{decision} AI request",
                  f"#{aid} {result['module']}__{result['tool']} from mcp:{result['client_name']} -> {result['status']}")
        return jsonify(ok=True, approval=result, user=user)

    # ------------------------------------------------------------------ housekeeping

    @app.before_request
    def prune_calls():
        """Cheap retention: at most once an hour, drop call logs past retention."""
        state = app.extensions.setdefault("prune", {"at": datetime.min})
        t = now()
        if t - state["at"] < timedelta(hours=1):
            return
        state["at"] = t
        cutoff = iso(t - timedelta(days=app.config["CALL_RETENTION_DAYS"]))
        conn = get_db()
        conn.execute("DELETE FROM calls WHERE ts < ?", (cutoff,))
        conn.execute("DELETE FROM pairing_codes WHERE expires_at < ?", (cutoff,))
        conn.commit()
