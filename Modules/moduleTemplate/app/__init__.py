"""Reference module for Home Services Hub.

Copy this folder to start a new module. It implements the module contract
(/api/health, /api/manifest, /api/widget, /api/alerts), uses the shared UI kit,
and shows a protected action verified by the hub's household PIN service.

Demo feature: a shared tap counter. Tapping is open to everyone; reset needs a PIN.
"""
import logging
import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

import requests
from flask import Flask, g, jsonify, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

# ---- Edit this block for a new module -------------------------------------
MANIFEST = {
    "id": "template",
    "name": "Template Module",
    "icon": "grid",            # any symbol id in /kit/icons.svg
    "color": "#5b6cc2",
    "version": "0.1.0",
    "description": "Reference module implementing the HSH module contract.",
    "has_widget": True,
}
# ---------------------------------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger(__name__)


def create_app() -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    # Caddy strips /template and sends X-Forwarded-Prefix, so url_for() builds /template/... URLs.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    data_dir = Path(os.environ.get("HSH_DATA_DIR", "/data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    app.config.update(
        DB_PATH=data_dir / f"{MANIFEST['id']}.db",
        HUB_URL=os.environ.get("HUB_URL", "http://hub:5000").rstrip("/"),
        KIT_URL=os.environ.get("KIT_URL", "/kit").rstrip("/"),
    )
    migrate(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject():
        return {"kit": app.config["KIT_URL"], "module": MANIFEST}

    register_contract(app)
    register_routes(app)

    # Optional MCP tools: one file per tool in app/tools/ (see app/tools/__init__.py).
    from datetime import datetime
    from . import tools
    tools.register(app, lambda context: tools.context(get_db(), datetime.now(), context, app))
    return app


# ---------- database ----------

def migrate(db_path):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            if path.stem not in applied:
                conn.executescript(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (path.stem, now_iso()))
                conn.commit()
    finally:
        conn.close()


def get_db():
    if "db" not in g:
        from flask import current_app
        g.db = sqlite3.connect(current_app.config["DB_PATH"])
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def now_iso():
    return datetime.now().isoformat(timespec="seconds")


# ---------- hub helpers (copy these into every module) ----------

def hub_verify_pin(app, pin: str):
    """Returns (user_dict, None) or (None, (error, http_status))."""
    try:
        r = requests.post(
            f"{app.config['HUB_URL']}/api/internal/pin/verify",
            json={"pin": pin, "client": request.remote_addr, "module": MANIFEST["id"]},
            timeout=5,
        )
    except requests.RequestException:
        return None, ("Hub unreachable, cannot verify PIN", 503)
    if r.status_code == 200:
        return r.json()["user"], None
    try:
        err = r.json().get("error", "PIN rejected")
    except ValueError:
        err = "PIN rejected"
    return None, (err, r.status_code if r.status_code in (401, 429) else 502)


def hub_audit(app, user: str, action: str, detail: str | None = None):
    try:
        requests.post(f"{app.config['HUB_URL']}/api/internal/audit",
                      json={"user": user, "module": MANIFEST["id"], "action": action, "detail": detail},
                      timeout=3)
    except requests.RequestException:
        log.warning("audit log failed for %s", action)


# ---------- module contract ----------

def tap_stats():
    db = get_db()
    total = db.execute("SELECT COUNT(*) FROM taps").fetchone()[0]
    today = db.execute("SELECT COUNT(*) FROM taps WHERE ts >= ?", (date.today().isoformat(),)).fetchone()[0]
    return total, today


def register_contract(app):
    @app.get("/api/health")
    def health():
        try:
            get_db().execute("SELECT 1")
        except sqlite3.Error as exc:
            return jsonify(status="down", detail=str(exc)), 503
        return jsonify(status="ok", detail="")

    @app.get("/api/manifest")
    def manifest():
        return jsonify(MANIFEST)

    @app.get("/api/widget")
    def widget():
        total, today = tap_stats()
        return jsonify(type="stat", items=[
            {"label": "Taps today", "value": today},
            {"label": "All time", "value": total},
        ])

    @app.get("/api/alerts")
    def alerts():
        total, _ = tap_stats()
        if total >= 100:
            return jsonify([{"level": "warn", "text": f"Tap counter is at {total}. Maybe reset it?", "link": "/template/"}])
        return jsonify([])


# ---------- module UI + actions ----------

def register_routes(app):
    @app.get("/")
    def index():
        total, today = tap_stats()
        recent = get_db().execute("SELECT ts, user FROM taps ORDER BY id DESC LIMIT 10").fetchall()
        return render_template("index.html", total=total, today=today, recent=recent)

    @app.post("/api/tap")
    def tap():
        db = get_db()
        db.execute("INSERT INTO taps (ts, user) VALUES (?, ?)", (now_iso(), "Household"))
        db.commit()
        total, today = tap_stats()
        return jsonify(total=total, today=today)

    @app.post("/api/reset")
    def reset():
        """Protected action: requires a household PIN, verified by the hub."""
        body = request.get_json(silent=True) or {}
        user, err = hub_verify_pin(app, str(body.get("pin", "")))
        if err:
            return jsonify(error=err[0]), err[1]
        db = get_db()
        count = db.execute("SELECT COUNT(*) FROM taps").fetchone()[0]
        db.execute("DELETE FROM taps")
        db.commit()
        hub_audit(app, user["name"], "reset counter", f"cleared {count} taps")
        return jsonify(ok=True, user=user, cleared=count)
