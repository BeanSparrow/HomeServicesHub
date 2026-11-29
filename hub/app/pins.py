"""Household members and PIN verification (with a simple brute-force lockout)."""
import re
import threading
import time

from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, now_iso

PIN_RE = re.compile(r"^\d{4}$")  # exactly 4 digits; the PIN pad (kit/hsh.js PIN_LENGTH) auto-submits at 4
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

LOCK_AFTER_FAILURES = 5
LOCK_SECONDS = 60

_failures: dict[str, tuple[int, float]] = {}  # client -> (count, locked_until)
_lock = threading.Lock()


class PinError(ValueError):
    pass


def valid_pin(pin) -> bool:
    return isinstance(pin, str) and bool(PIN_RE.match(pin))


def list_users():
    return get_db().execute("SELECT id, name, color, created_at FROM users ORDER BY id").fetchall()


def user_count() -> int:
    return get_db().execute("SELECT COUNT(*) FROM users").fetchone()[0]


def public_user(row) -> dict:
    return {"id": row["id"], "name": row["name"], "color": row["color"]}


def _match(pin: str, exclude_id: int | None = None):
    for row in get_db().execute("SELECT * FROM users").fetchall():
        if row["id"] != exclude_id and check_password_hash(row["pin_hash"], pin):
            return row
    return None


def lock_remaining(client: str) -> int:
    with _lock:
        _, until = _failures.get(client, (0, 0))
    return max(0, int(until - time.time() + 0.999))


def verify(pin: str, client: str):
    """Returns (user_row | None, locked_seconds)."""
    remaining = lock_remaining(client)
    if remaining:
        return None, remaining
    user = _match(pin) if valid_pin(pin) else None
    with _lock:
        if user:
            _failures.pop(client, None)
            return user, 0
        count, _ = _failures.get(client, (0, 0))
        count += 1
        until = time.time() + LOCK_SECONDS if count >= LOCK_AFTER_FAILURES else 0
        _failures[client] = (0 if until else count, until)
    return None, lock_remaining(client)


def _check_fields(name: str, color: str):
    name = (name or "").strip()
    if not name or len(name) > 40:
        raise PinError("Name is required (max 40 characters).")
    if not COLOR_RE.match(color or ""):
        raise PinError("Pick a valid colour.")
    return name


def _check_pin(pin: str, pin2: str, exclude_id: int | None = None):
    if not valid_pin(pin):
        raise PinError("PIN must be exactly 4 digits.")
    if pin != pin2:
        raise PinError("PINs do not match.")
    if _match(pin, exclude_id):
        raise PinError("That PIN is already used by someone else.")


def create_user(name: str, color: str, pin: str, pin2: str) -> int:
    name = _check_fields(name, color)
    _check_pin(pin, pin2)
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE name = ?", (name,)).fetchone():
        raise PinError("That name already exists.")
    cur = db.execute(
        "INSERT INTO users (name, color, pin_hash, created_at) VALUES (?, ?, ?, ?)",
        (name, color, generate_password_hash(pin), now_iso()),
    )
    db.commit()
    return cur.lastrowid


def update_user(user_id: int, name: str, color: str, pin: str = "", pin2: str = ""):
    name = _check_fields(name, color)
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE name = ? AND id != ?", (name, user_id)).fetchone():
        raise PinError("That name already exists.")
    db.execute("UPDATE users SET name = ?, color = ? WHERE id = ?", (name, color, user_id))
    if pin or pin2:
        _check_pin(pin, pin2, exclude_id=user_id)
        db.execute("UPDATE users SET pin_hash = ? WHERE id = ?", (generate_password_hash(pin), user_id))
    db.commit()


def delete_user(user_id: int):
    if user_count() <= 1:
        raise PinError("At least one household member is required.")
    db = get_db()
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
