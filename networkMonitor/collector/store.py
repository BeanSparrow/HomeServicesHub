"""Write-side logic: merge observations into devices/nodes/wifi tables and record events.

All functions take an open sqlite3 connection and a timestamp so they can be unit-tested.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import parsers
from .db import now_iso

NODE_SAMPLE_SECONDS = 300


# ---------- devices ----------

def observe_devices(conn, observations: list[dict], source: str, ts: datetime, oui=None) -> dict:
    """Upsert devices seen by a source ('deco', 'arp').

    Each observation needs 'mac'; Deco observations also carry hostname/band/network/speeds.
    Returns counts: {'seen', 'new', 'came_online', 'ip_changes'}.
    """
    stamp = now_iso(ts)
    counts = {"seen": 0, "new": 0, "came_online": 0, "ip_changes": 0}
    for obs in observations:
        mac = obs["mac"]
        row = conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
        counts["seen"] += 1
        if row is None:
            conn.execute(
                "INSERT INTO devices (mac, type, vendor, private_mac, hostname, client_type, last_ip, band, network,"
                " online, down_rate, up_rate, last_source, first_seen, last_seen)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
                (mac, obs.get("client_type"), oui.vendor(mac) if oui else None, int(parsers.is_private_mac(mac)),
                 obs.get("hostname"), obs.get("client_type"), obs.get("ip"), obs.get("band"), obs.get("network"),
                 obs.get("down"), obs.get("up"), source, stamp, stamp),
            )
            _device_event(conn, stamp, mac, "new", f"{source} {obs.get('ip') or ''}".strip())
            _device_event(conn, stamp, mac, "online", source)
            counts["new"] += 1
            counts["came_online"] += 1
            continue

        if not row["online"]:
            _device_event(conn, stamp, mac, "online", source)
            counts["came_online"] += 1
        if obs.get("ip") and row["last_ip"] and obs["ip"] != row["last_ip"]:
            _device_event(conn, stamp, mac, "ip_change", f"{row['last_ip']} -> {obs['ip']}")
            counts["ip_changes"] += 1

        if source == "deco":
            conn.execute(
                "UPDATE devices SET online = 1, last_seen = ?, last_source = ?, last_ip = COALESCE(?, last_ip),"
                " hostname = COALESCE(?, hostname), client_type = COALESCE(?, client_type),"
                " band = ?, network = ?, down_rate = ?, up_rate = ?,"
                " vendor = COALESCE(vendor, ?) WHERE mac = ?",
                (stamp, source, obs.get("ip"), obs.get("hostname"), obs.get("client_type"),
                 obs.get("band"), obs.get("network"), obs.get("down"), obs.get("up"),
                 oui.vendor(mac) if oui else None, mac),
            )
        else:
            conn.execute(
                "UPDATE devices SET online = 1, last_seen = ?, last_source = ?, last_ip = COALESCE(?, last_ip),"
                " vendor = COALESCE(vendor, ?) WHERE mac = ?",
                (stamp, source, obs.get("ip"), oui.vendor(mac) if oui else None, mac),
            )
    return counts


def refresh_by_ip(conn, ips: list[str], ts: datetime) -> int:
    """Ping-sweep results (no MACs): refresh last_seen for known devices at those IPs."""
    if not ips:
        return 0
    stamp = now_iso(ts)
    refreshed = 0
    for ip in ips:
        row = conn.execute(
            "SELECT mac, online FROM devices WHERE last_ip = ? ORDER BY last_seen DESC LIMIT 1", (ip,)
        ).fetchone()
        if row is None:
            continue
        if not row["online"]:
            _device_event(conn, stamp, row["mac"], "online", "ping")
        conn.execute("UPDATE devices SET online = 1, last_seen = ?, last_source = 'ping' WHERE mac = ?",
                     (stamp, row["mac"]))
        refreshed += 1
    return refreshed


def sweep_offline(conn, ts: datetime, grace_seconds: int, last_source_ok: datetime | None) -> int:
    """Mark devices offline when no source has seen them within the grace window.

    Guard: if no source has succeeded recently, we can't tell 'offline' from 'we're blind',
    so nothing is marked offline.
    """
    if last_source_ok is None or (ts - last_source_ok).total_seconds() > grace_seconds:
        return 0
    cutoff = now_iso(ts - timedelta(seconds=grace_seconds))
    rows = conn.execute("SELECT mac FROM devices WHERE online = 1 AND last_seen < ?", (cutoff,)).fetchall()
    stamp = now_iso(ts)
    for r in rows:
        conn.execute("UPDATE devices SET online = 0, down_rate = NULL, up_rate = NULL WHERE mac = ?", (r["mac"],))
        _device_event(conn, stamp, r["mac"], "offline", None)
    return len(rows)


def record_usage(conn, observations: list[dict], ts: datetime) -> None:
    """Fold Deco per-client rates into hourly buckets."""
    hour = ts.strftime("%Y-%m-%dT%H")
    for obs in observations:
        down, up = obs.get("down"), obs.get("up")
        if down is None and up is None:
            continue
        down, up = down or 0, up or 0
        conn.execute(
            "INSERT INTO usage_hourly (mac, hour, samples, sum_down, sum_up, max_down, max_up)"
            " VALUES (?, ?, 1, ?, ?, ?, ?)"
            " ON CONFLICT(mac, hour) DO UPDATE SET samples = samples + 1,"
            " sum_down = sum_down + excluded.sum_down, sum_up = sum_up + excluded.sum_up,"
            " max_down = MAX(max_down, excluded.max_down), max_up = MAX(max_up, excluded.max_up)",
            (obs["mac"], hour, down, up, down, up),
        )


def _device_event(conn, stamp, mac, event, detail):
    conn.execute("INSERT INTO device_events (ts, mac, event, detail) VALUES (?, ?, ?, ?)", (stamp, mac, event, detail))


# ---------- nodes ----------

NODE_FIELDS = ("name", "model", "role", "ip", "fw", "hw", "parent_mac", "backhaul_bands",
               "status", "inet_status", "level_2g", "level_5g")


def observe_nodes(conn, nodes: list[dict], ts: datetime) -> dict:
    stamp = now_iso(ts)
    counts = {"nodes": len(nodes), "changes": 0}
    seen = set()
    last_sample = conn.execute("SELECT MAX(ts) AS t FROM node_samples").fetchone()["t"]
    sample_due = last_sample is None or (ts - datetime.fromisoformat(last_sample)).total_seconds() >= NODE_SAMPLE_SECONDS

    for n in nodes:
        seen.add(n["mac"])
        row = conn.execute("SELECT * FROM nodes WHERE mac = ?", (n["mac"],)).fetchone()
        changed = False
        if row is None:
            conn.execute(
                f"INSERT INTO nodes (mac, {', '.join(NODE_FIELDS)}, online, first_seen, last_seen)"
                f" VALUES (?, {', '.join('?' * len(NODE_FIELDS))}, 1, ?, ?)",
                (n["mac"], *(n[f] for f in NODE_FIELDS), stamp, stamp),
            )
            _node_event(conn, stamp, n["mac"], "new", n.get("name"))
            changed = True
        else:
            if not row["online"]:
                _node_event(conn, stamp, n["mac"], "online", None)
                changed = True
            if row["status"] != n["status"]:
                _node_event(conn, stamp, n["mac"], "status", f"{row['status']} -> {n['status']}")
                changed = True
            if row["inet_status"] != n["inet_status"]:
                _node_event(conn, stamp, n["mac"], "inet", f"{row['inet_status']} -> {n['inet_status']}")
                changed = True
            if row["fw"] and n["fw"] and row["fw"] != n["fw"]:
                _node_event(conn, stamp, n["mac"], "fw_change", f"{row['fw']} -> {n['fw']}")
            if (row["level_2g"], row["level_5g"]) != (n["level_2g"], n["level_5g"]):
                changed = True
            conn.execute(
                f"UPDATE nodes SET {', '.join(f + ' = ?' for f in NODE_FIELDS)}, online = 1, last_seen = ? WHERE mac = ?",
                (*(n[f] for f in NODE_FIELDS), stamp, n["mac"]),
            )
        if changed or sample_due:
            conn.execute(
                "INSERT INTO node_samples (ts, mac, status, inet_status, level_2g, level_5g) VALUES (?, ?, ?, ?, ?, ?)",
                (stamp, n["mac"], n["status"], n["inet_status"], n["level_2g"], n["level_5g"]),
            )
            counts["changes"] += int(changed)

    # A unit missing from a successful device_list read is offline.
    for r in conn.execute("SELECT mac FROM nodes WHERE online = 1").fetchall():
        if r["mac"] not in seen:
            conn.execute("UPDATE nodes SET online = 0 WHERE mac = ?", (r["mac"],))
            _node_event(conn, stamp, r["mac"], "offline", "missing from device list")
            conn.execute("INSERT INTO node_samples (ts, mac, status) VALUES (?, ?, 'missing')", (stamp, r["mac"]))
            counts["changes"] += 1
    return counts


def _node_event(conn, stamp, mac, event, detail):
    conn.execute("INSERT INTO node_events (ts, mac, event, detail) VALUES (?, ?, ?, ?)", (stamp, mac, event, detail))


# ---------- wifi / deco health ----------

WIFI_FIELDS = ("host_2g", "host_5g", "guest_2g", "guest_5g", "iot")


def observe_wifi(conn, wlan: dict, ts: datetime) -> bool:
    """Insert a wifi_state row only when something changed. Returns True if written."""
    last = conn.execute(f"SELECT {', '.join(WIFI_FIELDS)} FROM wifi_state ORDER BY id DESC LIMIT 1").fetchone()
    current = tuple(wlan.get(f) for f in WIFI_FIELDS)
    if last is not None and tuple(last) == current:
        return False
    conn.execute(
        f"INSERT INTO wifi_state (ts, {', '.join(WIFI_FIELDS)}) VALUES (?, ?, ?, ?, ?, ?)",
        (now_iso(ts), *current),
    )
    return True


def record_performance(conn, perf: dict, ts: datetime) -> None:
    conn.execute("INSERT INTO deco_health (ts, cpu, mem) VALUES (?, ?, ?)", (now_iso(ts), perf.get("cpu"), perf.get("mem")))
