"""Internet health checks, outage tracking, and LAN scanning (arp-scan / fping)."""
from __future__ import annotations

import logging
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime

from . import parsers
from .db import now_iso

log = logging.getLogger(__name__)

PING_COUNT = 3
PING_TIMEOUT = 1.0
DOWN_CHECKS_TO_OPEN = 2  # consecutive failed checks before an outage is opened


# ---------- internet ----------

@dataclass
class PingResult:
    alive: bool
    avg_ms: float | None
    loss: float  # 0..1


def ping(host: str, privileged: bool) -> PingResult:
    from icmplib import ping as icmp_ping
    try:
        r = icmp_ping(host, count=PING_COUNT, interval=0.2, timeout=PING_TIMEOUT, privileged=privileged)
        return PingResult(r.is_alive, round(r.avg_rtt, 1) if r.is_alive else None, r.packet_loss)
    except Exception as exc:  # permission errors, name resolution, etc.
        log.debug("ping %s failed: %s", host, exc)
        return PingResult(False, None, 1.0)


def dns_lookup_ms(host: str) -> float | None:
    start = time.perf_counter()
    try:
        socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return None
    return round((time.perf_counter() - start) * 1000, 1)


def run_internet_check(gateway: str, targets: list[str], dns_host: str, privileged: bool, pinger=ping, dns=dns_lookup_ms) -> dict:
    gw = pinger(gateway, privileged) if gateway else PingResult(False, None, 1.0)
    ext = [pinger(t, privileged) for t in targets]
    alive = [r for r in ext if r.alive]
    dns_ms = dns(dns_host)
    return {
        "gw_ms": gw.avg_ms,
        "gw_loss": gw.loss,
        "ext_ms": round(sum(r.avg_ms for r in alive) / len(alive), 1) if alive else None,
        "ext_loss": round(sum(r.loss for r in ext) / len(ext), 3) if ext else None,
        "dns_ms": dns_ms,
        # Up if any external target answers, or DNS works (some ISPs drop ICMP).
        "up": int(bool(alive) or dns_ms is not None),
        "gw_alive": gw.alive,
    }


class OutageTracker:
    """Opens an outage after N consecutive down checks; closes it on the first up check.

    State lives in the outages table (end IS NULL = ongoing) so restarts are safe.
    """

    def __init__(self):
        self.down_streak = 0
        self.first_down_ts: str | None = None

    def update(self, conn, result: dict, ts: datetime) -> str | None:
        stamp = now_iso(ts)
        open_row = conn.execute("SELECT id, start FROM outages WHERE end IS NULL ORDER BY id DESC LIMIT 1").fetchone()
        if result["up"]:
            self.down_streak, self.first_down_ts = 0, None
            if open_row:
                duration = int((ts - datetime.fromisoformat(open_row["start"])).total_seconds())
                conn.execute("UPDATE outages SET end = ?, duration_s = ? WHERE id = ?", (stamp, duration, open_row["id"]))
                log.warning("Internet back after %ss", duration)
                return "closed"
            return None
        self.down_streak += 1
        if self.first_down_ts is None:
            self.first_down_ts = stamp
        if open_row is None and self.down_streak >= DOWN_CHECKS_TO_OPEN:
            cause = "upstream" if result.get("gw_alive") else "local"
            conn.execute("INSERT INTO outages (start, cause) VALUES (?, ?)", (self.first_down_ts, cause))
            log.warning("Internet outage opened (%s)", cause)
            return "opened"
        return None


def record_internet_check(conn, result: dict, ts: datetime) -> None:
    conn.execute(
        "INSERT INTO internet_checks (ts, gw_ms, gw_loss, ext_ms, ext_loss, dns_ms, up) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (now_iso(ts), result["gw_ms"], result["gw_loss"], result["ext_ms"], result["ext_loss"], result["dns_ms"], result["up"]),
    )


# ---------- LAN scan ----------

class ScanUnavailable(Exception):
    pass


def arp_scan(subnet: str, timeout: int = 45) -> list[dict]:
    """Requires host networking + NET_RAW (Ubuntu server). Returns [{'ip', 'mac'}]."""
    if not shutil.which("arp-scan"):
        raise ScanUnavailable("arp-scan not installed")
    proc = subprocess.run(
        ["arp-scan", "--plain", "--quiet", "--ignoredups", "--retry=2", subnet],
        capture_output=True, text=True, timeout=timeout,
    )
    if proc.returncode != 0 and not proc.stdout:
        raise ScanUnavailable(f"arp-scan failed: {proc.stderr.strip()[:200]}")
    return parsers.parse_arp_scan(proc.stdout)


def ping_sweep(subnet: str, timeout: int = 45) -> list[str]:
    """Dev fallback (no MACs). Returns alive IPs."""
    if not shutil.which("fping"):
        raise ScanUnavailable("fping not installed")
    proc = subprocess.run(
        ["fping", "-a", "-q", "-r", "1", "-t", "300", "-g", subnet],
        capture_output=True, text=True, timeout=timeout,
    )
    # fping exits 1 when some hosts are unreachable; that's normal.
    if proc.returncode not in (0, 1):
        raise ScanUnavailable(f"fping failed ({proc.returncode}): {proc.stderr.strip()[:200]}")
    return parsers.parse_fping(proc.stdout)
