"""Client registry: keys, grants and one-time pairing codes."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from datetime import datetime, timedelta

from . import iso

LEVELS = ("none", "read", "write", "protected")
RANK = {lvl: i for i, lvl in enumerate(LEVELS)}
TIER_NEEDS = {"read": "read", "write": "write", "protected": "protected"}
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no 0/O/1/I/L
PAIR_FAILS_LIMIT, PAIR_LOCK_SECONDS = 5, 300

_pair_fails: dict[str, tuple[int, float]] = {}
_pair_lock = threading.Lock()


class RegistryError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def normalize_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch in CODE_ALPHABET)


# ---------- clients ----------

def client_by_key(conn, key: str):
    if not key or not key.startswith("hshk_"):
        return None
    row = conn.execute("SELECT * FROM clients WHERE key_hash = ?", (sha(key),)).fetchone()
    return row if row and row["enabled"] else None


def touch(conn, client_id: int, ip: str | None, now: datetime) -> None:
    """Record last seen (at most once a minute to avoid a write per call)."""
    row = conn.execute("SELECT last_seen FROM clients WHERE id = ?", (client_id,)).fetchone()
    if row and row["last_seen"] and (now - datetime.fromisoformat(row["last_seen"])).total_seconds() < 60:
        return
    conn.execute("UPDATE clients SET last_seen = ?, last_ip = ? WHERE id = ?", (iso(now), ip, client_id))
    conn.commit()


def list_clients(conn) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM clients ORDER BY enabled DESC, name"):
        c = dict(r)
        c.pop("key_hash", None)
        c["grants"] = grants(conn, r["id"])
        out.append(c)
    return out


def grants(conn, client_id: int) -> dict:
    return {r["module"]: r["level"] for r in conn.execute("SELECT module, level FROM grants WHERE client_id = ?", (client_id,))}


def level_for(client, client_grants: dict, module: str) -> str:
    return client_grants.get(module) or client["default_level"] or "none"


def allowed(level: str, tier: str) -> bool:
    return RANK.get(level, 0) >= RANK[TIER_NEEDS[tier]]


def set_grants(conn, client_id: int, new_grants: dict, default_level: str | None) -> None:
    for module, level in new_grants.items():
        if level not in LEVELS:
            raise RegistryError(f"invalid level '{level}' for {module}")
    if default_level is not None:
        if default_level not in LEVELS:
            raise RegistryError(f"invalid default level '{default_level}'")
        conn.execute("UPDATE clients SET default_level = ? WHERE id = ?", (default_level, client_id))
    conn.execute("DELETE FROM grants WHERE client_id = ?", (client_id,))
    conn.executemany("INSERT INTO grants (client_id, module, level) VALUES (?, ?, ?)",
                     [(client_id, m, lvl) for m, lvl in new_grants.items()])
    conn.commit()


def get_client(conn, client_id: int):
    row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
    if row is None:
        raise RegistryError("Client not found", 404)
    return row


# ---------- pairing ----------

def create_pairing_code(conn, client_name: str | None, owner: str | None, default_level: str,
                        created_by: str, now: datetime, minutes: int) -> tuple[str, str]:
    if default_level not in LEVELS:
        raise RegistryError("invalid default level")
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
    expires = now + timedelta(minutes=minutes)
    conn.execute(
        "INSERT INTO pairing_codes (code_hash, client_name, owner, default_level, created_by, created_at, expires_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (sha(raw), (client_name or "").strip()[:60] or None, owner or None, default_level, created_by, iso(now), iso(expires)))
    conn.commit()
    return f"{raw[:4]}-{raw[4:]}", iso(expires)


def _pair_locked(ip: str) -> int:
    with _pair_lock:
        fails, until = _pair_fails.get(ip, (0, 0))
    return max(0, int(until - time.time() + 0.999))


def _pair_failed(ip: str) -> None:
    with _pair_lock:
        fails, _ = _pair_fails.get(ip, (0, 0))
        fails += 1
        _pair_fails[ip] = (0, time.time() + PAIR_LOCK_SECONDS) if fails >= PAIR_FAILS_LIMIT else (fails, 0)


def redeem(conn, code: str, device_name: str | None, ip: str, now: datetime) -> tuple[dict, str]:
    """Exchange a pairing code for a new client + key. Returns (client_dict, key)."""
    wait = _pair_locked(ip)
    if wait:
        raise RegistryError(f"Too many wrong codes. Try again in {wait}s.", 429)
    norm = normalize_code(code)
    row = conn.execute("SELECT * FROM pairing_codes WHERE code_hash = ?", (sha(norm),)).fetchone() if len(norm) == 8 else None
    if row is None or row["used_at"] or datetime.fromisoformat(row["expires_at"]) < now:
        _pair_failed(ip)
        raise RegistryError("Invalid or expired pairing code. Create a new one on the hub (AI Access > Devices).", 401)
    key = "hshk_" + secrets.token_urlsafe(32)
    device = "".join(ch for ch in (device_name or "") if ch.isalnum() or ch in " ._-").strip()[:40]
    name = row["client_name"] or device or "Unnamed device"
    if row["client_name"] and device and device.lower() not in row["client_name"].lower():
        name = f"{row['client_name']} ({device})"
    cur = conn.execute(
        "INSERT INTO clients (name, owner, key_hash, key_prefix, default_level, created_at, created_by, last_ip)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (name[:80], row["owner"], sha(key), key[:12], row["default_level"], iso(now), row["created_by"], ip))
    conn.execute("UPDATE pairing_codes SET used_at = ?, client_id = ? WHERE id = ?", (iso(now), cur.lastrowid, row["id"]))
    conn.commit()
    return dict(get_client(conn, cur.lastrowid)), key
