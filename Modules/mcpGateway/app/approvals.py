"""Approval queue for protected tools: an AI requests, a household member approves with a PIN, the gateway runs it."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from . import iso
from .registry import RegistryError


def expire_old(conn, now: datetime) -> int:
    n = conn.execute("UPDATE approvals SET status = 'expired' WHERE status = 'pending' AND expires_at < ?",
                     (iso(now),)).rowcount
    if n:
        conn.commit()
    return n


def create(conn, client, tool: dict, args: dict, now: datetime, minutes: int) -> int:
    cur = conn.execute(
        "INSERT INTO approvals (client_id, client_name, module, tool, args, created_at, expires_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (client["id"], client["name"], tool["module"], tool["name"], json.dumps(args), iso(now),
         iso(now + timedelta(minutes=minutes))))
    conn.commit()
    return cur.lastrowid


def get(conn, approval_id: int, now: datetime) -> dict | None:
    expire_old(conn, now)
    row = conn.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row is None:
        return None
    a = dict(row)
    a["args"] = json.loads(a["args"] or "{}")
    a["result"] = json.loads(a["result"]) if a["result"] else None
    return a


def listing(conn, now: datetime, pending: bool, limit: int = 30) -> list[dict]:
    expire_old(conn, now)
    sql = "SELECT * FROM approvals WHERE status {} 'pending' ORDER BY id DESC LIMIT ?".format("=" if pending else "!=")
    out = []
    for r in conn.execute(sql, (limit,)):
        a = dict(r)
        a["args"] = json.loads(a["args"] or "{}")
        out.append(a)
    return out


def decide(conn, approval_id: int, approve: bool, approver: str, catalog: dict, call, now: datetime) -> dict:
    """Approve (and immediately run) or deny a pending request. call(tool, args, context) -> (result, error)."""
    a = get(conn, approval_id, now)
    if a is None:
        raise RegistryError("Approval not found", 404)
    if a["status"] != "pending":
        raise RegistryError(f"This request is already {a['status']}", 409)
    if not approve:
        conn.execute("UPDATE approvals SET status = 'denied', decided_by = ?, decided_at = ? WHERE id = ?",
                     (approver, iso(now), approval_id))
        conn.commit()
        return get(conn, approval_id, now)
    tool = catalog.get(f"{a['module']}__{a['tool']}")
    if tool is None:
        result, error = None, f"Tool {a['module']}__{a['tool']} is not available right now (module offline?)"
    else:
        result, error = call(tool, a["args"], {"client": a["client_name"], "approved_by": approver})
    conn.execute(
        "UPDATE approvals SET status = ?, decided_by = ?, decided_at = ?, result = ?, error = ? WHERE id = ?",
        ("failed" if error else "executed", approver, iso(now), json.dumps(result) if result is not None else None,
         error, approval_id))
    conn.commit()
    return get(conn, approval_id, now)


def pending_count(conn, now: datetime) -> int:
    expire_old(conn, now)
    return conn.execute("SELECT COUNT(*) FROM approvals WHERE status = 'pending'").fetchone()[0]
