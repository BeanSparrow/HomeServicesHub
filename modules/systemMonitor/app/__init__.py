"""systemMonitor ("System"): health, resource use and live logs for the hub's own Docker containers.

  docker.py    Docker API client (through the filtered socket proxy) + parsing helpers
  sampler.py   background stats sampler and in-memory snapshot
  rules.py     dashboard alert rules
  views.py     pages, JSON API, module contract
  tools/       AI tools, one per file
"""
import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import requests
from flask import Flask, g, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

MANIFEST = {
    "id": "system",
    "name": "System",
    "icon": "server",
    "color": "#c2763a",
    "version": "0.1.0",
    "description": "Container health, resource use and live logs.",
    "has_widget": True,
}

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger(__name__)


def create_app() -> Flask:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    data_dir = Path(os.environ.get("HSH_DATA_DIR", ROOT / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    app.config.update(
        DB_PATH=data_dir / "system.db",
        HUB_URL=os.environ.get("HUB_URL", "http://hub:5000").rstrip("/"),
        KIT_URL=os.environ.get("KIT_URL", "/kit").rstrip("/"),
        HOME_URL=os.environ.get("HSH_HOME_URL", "/"),   # where the overview's back button goes
        DOCKER_URL=os.environ.get("DOCKER_URL", "http://dockerproxy:2375"),
        PREFIX=os.environ.get("HSH_PROJECT_PREFIX", "hsh-"),
        SAMPLE_SECONDS=float(os.environ.get("HSH_SAMPLE_SECONDS", "30")),
        RETENTION_HOURS=float(os.environ.get("HSH_SAMPLE_RETENTION_HOURS", "48")),
    )
    migrate(app.config["DB_PATH"])
    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject():
        return {"kit": app.config["KIT_URL"], "module": MANIFEST, "home_url": app.config["HOME_URL"]}

    dev_kit = os.environ.get("HSH_DEV_KIT_DIR")
    if dev_kit:  # local development without Caddy
        kit_dir = Path(dev_kit).resolve()

        @app.get("/kit/<path:filename>")
        def dev_kit_files(filename):
            return send_from_directory(kit_dir, filename, max_age=0)

    from .docker import Docker
    from .sampler import Sampler
    docker = Docker(app.config["DOCKER_URL"], app.config["PREFIX"])
    sampler = Sampler(docker, app.config["DB_PATH"], app.config["SAMPLE_SECONDS"], app.config["RETENTION_HOURS"])
    app.extensions.update(docker=docker, sampler=sampler)
    if os.environ.get("HSH_SAMPLER", "1") != "0":  # tests turn this off
        sampler.start()

    from . import tools, views
    views.register(app)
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


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        from flask import current_app
        conn = sqlite3.connect(current_app.config["DB_PATH"], timeout=10)
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------- hub helpers ----------

def hub_verify_pin(app, pin: str):
    """Returns (user_dict, None) or (None, (error, http_status))."""
    try:
        r = requests.post(f"{app.config['HUB_URL']}/api/internal/pin/verify",
                          json={"pin": pin, "client": request.remote_addr, "module": MANIFEST["id"]}, timeout=5)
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
                      json={"user": user, "module": MANIFEST["id"], "action": action, "detail": detail}, timeout=3)
    except requests.RequestException:
        log.warning("audit log failed for %s", action)
