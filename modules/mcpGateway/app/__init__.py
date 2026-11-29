"""mcpGateway: MCP server that gives AI clients on the LAN controlled access to module tools.

See ARCHITECTURE.md. Pieces:
  rpc.py        MCP JSON-RPC endpoint (/rpc)
  upstream.py   module discovery (via the hub) + tool catalog + forwarding
  registry.py   clients, keys, grants, pairing codes
  approvals.py  approval queue for protected tools
  views.py      UI pages, admin actions (PIN), module contract
  connect.py    connect scripts for Windows / macOS / Linux
  tools/        built-in hub__* tools, one file each
"""
from __future__ import annotations

import logging
import os
import secrets
import sqlite3
from datetime import datetime
from pathlib import Path

from flask import Flask, g, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

ROOT = Path(__file__).resolve().parent.parent

MANIFEST = {
    "id": "mcp",
    "name": "AI Access",
    "icon": "bot",
    "color": "#8a5bc2",
    "version": "0.1.0",
    "description": "MCP server that lets Claude on your network use hub tools.",
    "has_widget": True,
}
SERVER_NAME = "home-services-hub"   # name used in Claude configs


def _load_env_file(path: Path) -> None:
    """Local runs only: fill os.environ from .env without overriding real env vars (TZ skipped)."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        if key.strip() != "TZ":
            os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def migrate(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
        applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for path in sorted((ROOT / "migrations").glob("*.sql")):
            if path.stem not in applied:
                conn.executescript(path.read_text(encoding="utf-8"))
                conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (path.stem, iso(datetime.now())))
                conn.commit()
    finally:
        conn.close()


def create_app() -> Flask:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    _load_env_file(ROOT / ".env")

    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    data_dir = Path(os.environ.get("HSH_DATA_DIR", ROOT / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / "web_secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    app.secret_key = os.environ.get("SECRET_KEY") or key_file.read_text().strip()
    app.config.update(
        DB_PATH=data_dir / "mcp.db",
        HUB_URL=os.environ.get("HUB_URL", "http://hub:5000").rstrip("/"),
        KIT_URL=os.environ.get("KIT_URL", "/kit").rstrip("/"),
        PUBLIC_URL=os.environ.get("HSH_PUBLIC_URL", "").rstrip("/"),   # e.g. http://192.168.1.50 (for connect commands)
        APPROVAL_MINUTES=int(os.environ.get("HSH_APPROVAL_MINUTES", "15")),
        PAIRING_MINUTES=int(os.environ.get("HSH_PAIRING_MINUTES", "15")),
        CALL_TIMEOUT=float(os.environ.get("HSH_TOOL_TIMEOUT_SECONDS", "100")),
        CALL_RETENTION_DAYS=int(os.environ.get("HSH_CALL_RETENTION_DAYS", "90")),
    )
    migrate(app.config["DB_PATH"])

    @app.teardown_appcontext
    def close_db(_exc=None):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    dev_kit = os.environ.get("HSH_DEV_KIT_DIR")
    if dev_kit:  # local development without Caddy
        kit_dir = Path(dev_kit).resolve()

        @app.get("/kit/<path:filename>")
        def dev_kit_files(filename):
            return send_from_directory(kit_dir, filename, max_age=0)

    from .upstream import Upstream
    app.extensions["upstream"] = Upstream(app.config["HUB_URL"], MANIFEST["id"])
    if os.environ.get("HSH_UPSTREAM_BACKGROUND", "1") != "0":  # tests turn this off
        app.extensions["upstream"].start_background()

    from . import connect, rpc, views
    views.register(app)
    rpc.register(app)
    connect.register(app)
    return app


def get_db() -> sqlite3.Connection:
    from flask import current_app
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DB_PATH"], timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def now() -> datetime:
    return datetime.now()


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")
