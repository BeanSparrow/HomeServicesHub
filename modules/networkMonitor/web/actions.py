"""Write-side actions shared by the UI routes and the MCP tool files.

Keeping them here means a page button and an AI tool always do exactly the same thing.
"""
from __future__ import annotations

from datetime import datetime

from . import data
from .tools import ToolError


class ActionError(ToolError):
    """Expected failure with a user-facing message and an HTTP status (also a ToolError for MCP tools)."""


def update_device(conn, mac: str, **fields) -> dict:
    """Partial update of user metadata. Keys: name, type, owner, notes, known. None clears text fields."""
    row = conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
    if row is None:
        raise ActionError(f"No device with MAC {mac}", 404)
    sets, values = [], []
    limits = {"name": 60, "owner": 40, "notes": 500}
    for key, limit in limits.items():
        if key in fields:
            value = (fields[key] or "").strip()[:limit] or None
            sets.append(f"{key} = ?")
            values.append(value)
    if "type" in fields and fields["type"] is not None:
        if fields["type"] not in data.DEVICE_TYPES:
            raise ActionError(f"type must be one of: {', '.join(data.DEVICE_TYPES)}")
        sets.append("type = ?")
        values.append(fields["type"])
    if "known" in fields and fields["known"] is not None:
        sets.append("known = ?")
        values.append(1 if fields["known"] else 0)
    if sets:
        conn.execute(f"UPDATE devices SET {', '.join(sets)} WHERE mac = ?", (*values, mac))
        conn.commit()
    updated = conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
    return {"mac": mac, "display": data.display_name(updated), **{k: updated[k] for k in ("name", "type", "owner", "notes", "known")}}


def mark_all_known(conn) -> int:
    n = conn.execute("UPDATE devices SET known = 1 WHERE known = 0").rowcount
    conn.commit()
    return n


def forget_device(conn, mac: str) -> str:
    """Delete a device and its history. Returns its display name."""
    row = conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
    if row is None:
        raise ActionError("Device not found", 404)
    for table in ("device_events", "usage_hourly", "device_daily", "devices"):
        conn.execute(f"DELETE FROM {table} WHERE mac = ?", (mac,))
    conn.commit()
    return data.display_name(row)


def queue_command(conn, ctype: str, requested_by: str, now: datetime, reuse_pending: bool) -> tuple[int, bool]:
    """Queue a collector command. Returns (id, already_pending).

    reuse_pending=True returns an existing queued/running command of the same type (speed tests);
    False raises if one is pending (reboots).
    """
    pending = data.pending_command(conn, ctype)
    if pending:
        if reuse_pending:
            return pending["id"], True
        raise ActionError(f"A {ctype} is already queued", 409)
    cur = conn.execute("INSERT INTO commands (ts, type, requested_by) VALUES (?, ?, ?)",
                       (data.iso(now), ctype, requested_by))
    conn.commit()
    return cur.lastrowid, False
