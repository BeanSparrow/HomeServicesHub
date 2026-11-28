"""SQLite access + numbered SQL migrations (migrations/NNN_name.sql)."""
import sqlite3
from datetime import datetime

from flask import current_app, g


def now_iso() -> str:
    """Local time (container TZ), second precision."""
    return datetime.now().isoformat(timespec="seconds")


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DB_PATH"])
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def migrate(db_path, migrations_dir):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
        for path in sorted(migrations_dir.glob("*.sql")):
            if path.stem in applied:
                continue
            conn.executescript(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations VALUES (?, ?)", (path.stem, now_iso()))
            conn.commit()
    finally:
        conn.close()


def audit(user: str, module: str, action: str, detail: str | None = None):
    db = get_db()
    db.execute(
        "INSERT INTO audit_log (ts, user, module, action, detail) VALUES (?, ?, ?, ?, ?)",
        (now_iso(), user, module, action, detail),
    )
    db.commit()


def init_app(app):
    migrate(app.config["DB_PATH"], app.config["MIGRATIONS_DIR"])
    app.teardown_appcontext(close_db)
