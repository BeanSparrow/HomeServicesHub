"""Our Life: a shared scrapbook. One page per person per day, sealed until the next morning, that builds up a Yearbook.

Module contract, app factory and database. The rules are in pages.py.
"""
import logging
import os
import secrets
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, current_app, g, jsonify, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from . import pages, pictures

MANIFEST = {
    "id": "life",
    "name": "Our Life",            # LIFE_NAME in .env replaces this
    "icon": "album",
    "color": "#2f55a4",
    "version": "0.1.1",
    "description": "A page a day from each of us, bound into a Yearbook.",
    "has_widget": True,
}

ROOT = Path(__file__).resolve().parent.parent


def create_app() -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    # Caddy strips /life and sends X-Forwarded-Prefix, so url_for() builds /life/... URLs.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    data_dir = Path(os.environ.get("HSH_DATA_DIR", "/data")).resolve()
    photos_dir = Path(os.environ.get("HSH_PHOTOS_DIR") or data_dir / "photos").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    photos_dir.mkdir(parents=True, exist_ok=True)
    manifest = {**MANIFEST, "name": os.environ.get("LIFE_NAME", "").strip()[:40] or MANIFEST["name"]}
    app.config.update(
        SECRET_KEY=secret_key(data_dir),
        SESSION_COOKIE_NAME="life_session",          # the hub's own cookie is "session"
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(days=400),
        DB_PATH=data_dir / "life.db",
        PHOTOS_DIR=photos_dir,
        HUB_URL=os.environ.get("HUB_URL", "http://hub:5000").rstrip("/"),
        KIT_URL=os.environ.get("KIT_URL", "/kit").rstrip("/"),
        DAY_STARTS=min(12, max(0, int(os.environ.get("LIFE_DAY_STARTS") or 5))),
        MAX_CONTENT_LENGTH=80 * 1024 * 1024,         # one photo per request
        NOW=datetime.now,                            # replaced in tests
    )
    migrate(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject():
        return {"kit": app.config["KIT_URL"], "module": manifest}

    dev_kit = os.environ.get("HSH_DEV_KIT_DIR")      # local run without the hub
    if dev_kit:
        app.add_url_rule("/kit/<path:name>", "dev_kit", lambda name: send_from_directory(Path(dev_kit).resolve(), name))

    from .views import bp
    app.register_blueprint(bp)
    register_contract(app, manifest)
    return app


def secret_key(data_dir: Path) -> str:
    """Signs the "remember me" cookies. Made once; two workers starting together must agree on it."""
    path = data_dir / "secret_key"
    try:
        with open(path, "x", encoding="ascii") as fh:
            fh.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    for _ in range(50):
        key = path.read_text(encoding="ascii").strip()
        if len(key) == 64:
            return key
        import time
        time.sleep(0.02)                             # the other worker is still writing it
    raise RuntimeError(f"{path} is damaged. Delete it to make a new one; everyone signs in again.")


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
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (path.stem, pages.iso(datetime.now())))
            conn.execute("COMMIT")
    finally:
        conn.close()


def get_db():
    if "db" not in g:
        g.db = pages.connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def now() -> datetime:
    return current_app.config["NOW"]()


def today():
    return pages.today(now(), current_app.config["DAY_STARTS"])


# ---------- module contract (polled by the hub: local data only) ----------

def size_text(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def register_contract(app, manifest):
    @app.get("/api/health")
    def health():
        try:
            get_db().execute("SELECT 1 FROM pages LIMIT 1")
        except sqlite3.Error as exc:
            return jsonify(status="down", detail=str(exc)), 503
        if not os.access(app.config["PHOTOS_DIR"], os.W_OK):
            return jsonify(status="degraded", detail="The photos folder can't be written to")
        return jsonify(status="ok", detail="")

    @app.get("/api/manifest")
    def show_manifest():
        return jsonify(manifest)

    @app.get("/api/widget")
    def widget():
        """The dashboard is open to anyone at home, so no words or photos here, and nothing about today's sealed pages."""
        db, day = get_db(), today()
        items = []
        this_year = next((y for y in pages.years(db, day) if y["year"] == day.year), None)
        yesterday = (day - timedelta(days=1)).isoformat()
        if yesterday in pages.day_marks(db, day, yesterday, yesterday):
            items.append({"text": "Yesterday's page is open", "state": "ok"})
        for s in pages.on_this_day(db, day, day)[:2]:
            items.append({"text": f"On this day in {s['day'][:4]}", "meta": "look back"})
        if this_year:
            n = this_year["days"]
            items.append({"text": f"{n} day{'' if n == 1 else 's'} in the {day.year} Yearbook"})
        return jsonify(type="list", items=items, empty="Write the first page")

    @app.get("/api/alerts")
    def alerts():
        free, _ = pictures.free_space(app.config["PHOTOS_DIR"])
        if free < pictures.STOP_BELOW:
            return jsonify([{"level": "crit", "text": f"Photo storage is full ({size_text(free)} left). New photos can't be added.", "link": "admin"}])
        if free < pictures.WARN_BELOW:
            return jsonify([{"level": "warn", "text": f"Photo storage is running low: {size_text(free)} left.", "link": "admin"}])
        return jsonify([])

    @app.get("/api/admin")
    def admin_info():
        """For the hub's Admin page (blocked from the LAN by Caddy)."""
        used = pages.storage(get_db(), now())
        free, total = pictures.free_space(app.config["PHOTOS_DIR"])
        note = f"{used['photos']:,} photo{'' if used['photos'] == 1 else 's'}"
        if used["per_day"]:
            days = max(0, free - pictures.STOP_BELOW) / used["per_day"]
            left = f"{days / 365:.0f} years" if days >= 730 else f"{days / 30:.0f} months" if days >= 60 else f"{days:.0f} days"
            note += ". Room for " + ("more than 50 years" if days > 50 * 365 else f"about {left}") + " at the current pace"
        return jsonify(storage={"used": used["bytes"], "free": free, "total": total, "note": note},
                       links=[{"text": "Reopen a locked page", "path": "admin"}])
