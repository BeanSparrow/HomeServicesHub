"""networkMonitor web app: UI pages, module contract, user actions.

Reads the collector's SQLite DB. Writes only user metadata (device names etc.) and queued commands.
"""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import Flask, g, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

from collector.config import MODULE_ROOT, _load_env_file
from collector.db import migrate

MANIFEST = {
    "id": "network",
    "name": "Network",
    "icon": "network",
    "color": "#2f7d9a",
    "version": "0.1.0",
    "description": "Devices, internet health and Deco mesh status.",
    "has_widget": True,
}


def create_app() -> Flask:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _load_env_file(MODULE_ROOT / ".env")

    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    data_dir = Path(os.environ.get("HSH_DATA_DIR", MODULE_ROOT / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    app.config.update(
        DB_PATH=data_dir / "network.db",
        HUB_URL=os.environ.get("HUB_URL", "http://hub:5000").rstrip("/"),
        KIT_URL=os.environ.get("KIT_URL", "/kit").rstrip("/"),
        SPEEDTEST_ENABLED=os.environ.get("SPEEDTEST_ACCEPT_LICENSE", "false").strip().lower() in {"1", "true", "yes"},
    )
    # Session key (flash messages only; there is no login). Generated once, shared by workers.
    key_file = data_dir / "web_secret_key"
    if not key_file.exists():
        import secrets
        key_file.write_text(secrets.token_hex(32))
    app.secret_key = os.environ.get("SECRET_KEY") or key_file.read_text().strip()

    # The collector normally creates the schema; do it here too so the UI works first.
    migrate(app.config["DB_PATH"])

    @app.teardown_appcontext
    def close_db(_exc=None):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    # Local development without Caddy: serve the hub's kit from this app.
    dev_kit = os.environ.get("HSH_DEV_KIT_DIR")
    if dev_kit:
        kit_dir = Path(dev_kit).resolve()

        @app.get("/kit/<path:filename>")
        def dev_kit_files(filename):
            return send_from_directory(kit_dir, filename, max_age=0)

    from . import filters, routes, tools
    filters.register(app)
    routes.register(app)
    # MCP tools: one file per tool in web/tools/, internal network only (see tools/__init__.py).
    tools.register(app, lambda context: tools.context(get_db(), now(), context, app))
    return app


def get_db() -> sqlite3.Connection:
    from flask import current_app
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DB_PATH"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000")
        g.db = conn
    return g.db


def now() -> datetime:
    return datetime.now()
