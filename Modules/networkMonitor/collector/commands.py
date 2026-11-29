"""Command queue: the web app inserts rows into `commands`; the collector executes them.

Types:
  speedtest  -> runs the Ookla CLI, stores a speedtests row
  reboot     -> reboots the whole Deco mesh (the web app verifies the PIN before queueing)
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
from datetime import datetime

from . import parsers
from .db import now_iso

log = logging.getLogger(__name__)
SPEEDTEST_TIMEOUT = 150


class CommandError(Exception):
    pass


def claim_next(conn) -> dict | None:
    row = conn.execute("SELECT * FROM commands WHERE status = 'queued' ORDER BY id LIMIT 1").fetchone()
    if row is None:
        return None
    conn.execute("UPDATE commands SET status = 'running', started_at = ? WHERE id = ? AND status = 'queued'",
                 (now_iso(), row["id"]))
    return dict(row)


def finish(conn, command_id: int, ok: bool, result: dict) -> None:
    conn.execute("UPDATE commands SET status = ?, result = ?, finished_at = ? WHERE id = ?",
                 ("done" if ok else "failed", json.dumps(result), now_iso(), command_id))


def recover_stuck(conn) -> int:
    """On startup: anything left 'running' by a crash or restart is marked failed."""
    cur = conn.execute("UPDATE commands SET status = 'failed', result = ?, finished_at = ? WHERE status = 'running'",
                       (json.dumps({"error": "collector restarted while running"}), now_iso()))
    return cur.rowcount


def run_speedtest(accept_license: bool, runner=subprocess.run) -> dict:
    if not accept_license:
        raise CommandError("Speed tests are disabled until SPEEDTEST_ACCEPT_LICENSE=true is set "
                           "(accepts the Ookla CLI licence and GDPR terms).")
    exe = shutil.which("speedtest")
    if not exe:
        raise CommandError("Ookla speedtest CLI is not installed in this container.")
    proc = runner([exe, "--accept-license", "--accept-gdpr", "-f", "json", "-p", "no"],
                  capture_output=True, text=True, timeout=SPEEDTEST_TIMEOUT)
    if proc.returncode != 0:
        raise CommandError(f"speedtest exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:300]}")
    # The CLI may print log lines before the JSON result; take the last JSON line.
    lines = [l for l in proc.stdout.splitlines() if l.strip().startswith("{")]
    if not lines:
        raise CommandError("speedtest produced no JSON result")
    return parsers.parse_speedtest(lines[-1])


def record_speedtest(conn, requested_by: str | None, ts: datetime, result: dict | None, error: str | None) -> int:
    r = result or {}
    cur = conn.execute(
        "INSERT INTO speedtests (ts, requested_by, status, down_mbps, up_mbps, ping_ms, jitter_ms, server, isp,"
        " result_url, error) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (now_iso(ts), requested_by, "ok" if result else "failed", r.get("down_mbps"), r.get("up_mbps"),
         r.get("ping_ms"), r.get("jitter_ms"), r.get("server"), r.get("isp"), r.get("result_url"), error),
    )
    return cur.lastrowid
