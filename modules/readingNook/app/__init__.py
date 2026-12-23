"""Reading Nook: a bookshelf of everything read, being read, and up next.

Module contract, app factory and database. The collection rules are in books.py.
"""
import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import Flask, g, jsonify, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from . import books

MANIFEST = {
    "id": "nook",
    "name": "The Reading Nook",   # NOOK_NAME in .env replaces this
    "icon": "book",
    "color": "#a63d57",
    "version": "0.2.0",
    "description": "Every book read, with dates, stars and reviews.",
    "has_widget": True,
}

ROOT = Path(__file__).resolve().parent.parent


def create_app() -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    # Caddy strips /nook and sends X-Forwarded-Prefix, so url_for() builds /nook/... URLs.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    data_dir = Path(os.environ.get("HSH_DATA_DIR", "/data")).resolve()
    (data_dir / "covers").mkdir(parents=True, exist_ok=True)
    manifest = {**MANIFEST, "name": os.environ.get("NOOK_NAME", "").strip()[:40] or MANIFEST["name"]}
    app.config.update(
        DB_PATH=data_dir / "nook.db",
        COVERS_DIR=data_dir / "covers",
        DISCORD_WEBHOOK_URL=os.environ.get("DISCORD_WEBHOOK_URL", "").strip(),
        NOOK_NAME=manifest["name"],
        KIT_URL=os.environ.get("KIT_URL", "/kit").rstrip("/"),
        MAX_CONTENT_LENGTH=12 * 1024 * 1024,
    )
    migrate(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject():
        return {"kit": app.config["KIT_URL"], "module": manifest}

    dev_kit = os.environ.get("HSH_DEV_KIT_DIR")  # local run without the hub
    if dev_kit:
        app.add_url_rule("/kit/<path:name>", "dev_kit", lambda name: send_from_directory(Path(dev_kit).resolve(), name))

    from .views import bp
    app.register_blueprint(bp)
    register_contract(app, manifest)

    # AI tools for the MCP gateway: one file per tool in app/tools/.
    from . import tools
    tools.register(app, lambda context: tools.context(get_db(), datetime.now(), context, app))
    return app


# ---------- database ----------

def migrate(db_path):
    conn = sqlite3.connect(db_path, timeout=10, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        # Two gunicorn workers start together: take the write lock before looking, so only one applies each file.
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
            if not conn.execute("SELECT 1 FROM schema_migrations WHERE version = ?", (path.stem,)).fetchone():
                buffer = ""
                for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
                    buffer += line
                    if sqlite3.complete_statement(buffer):
                        conn.execute(buffer)
                        buffer = ""
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (path.stem, books.now_iso()))
            conn.execute("COMMIT")
    finally:
        conn.close()


def get_db():
    if "db" not in g:
        from flask import current_app
        g.db = books.connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# ---------- module contract (the hub polls these: local database only, never the internet) ----------

def register_contract(app, manifest):
    @app.get("/api/health")
    def health():
        try:
            get_db().execute("SELECT 1 FROM books LIMIT 1")
        except sqlite3.Error as exc:
            return jsonify(status="down", detail=str(exc)), 503
        return jsonify(status="ok", detail="")

    @app.get("/api/manifest")
    def show_manifest():
        return jsonify(manifest)

    @app.get("/api/widget")
    def widget():
        db = get_db()
        t = books.totals(db)
        reading = db.execute("SELECT title FROM books WHERE status = 'reading' AND deleted_at IS NULL"
                             " ORDER BY started DESC, id DESC LIMIT 3").fetchall()
        items = [{"text": r["title"], "meta": "reading now", "state": "ok"} for r in reading]
        if t["books"]:
            items.append({"text": f"{t['this_year']} read this year", "meta": f"{t['books']} in all"})
        return jsonify(type="list", items=items, empty="The shelf is waiting for its first book")

    @app.get("/api/alerts")
    def alerts():
        wanted = books.open_requests(get_db())
        return jsonify([{"level": "info", "text": f"Book request: {b['title']}", "link": f"#book-{b['id']}"} for b in wanted])
