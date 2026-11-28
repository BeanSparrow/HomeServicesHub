"""Nightly rollup: daily summaries for completed days, then purge detail past retention."""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

log = logging.getLogger(__name__)


def _days_pending(conn, table_daily: str, source_sql: str, today: date) -> list[str]:
    """Days present in the source but not yet summarised, excluding today."""
    have = {r[0] for r in conn.execute(f"SELECT DISTINCT day FROM {table_daily}")}
    days = {r[0] for r in conn.execute(source_sql)}
    return sorted(d for d in days if d and d < today.isoformat() and d not in have)


def summarise_internet(conn, day: str) -> None:
    rows = conn.execute("SELECT up, ext_ms FROM internet_checks WHERE substr(ts, 1, 10) = ?", (day,)).fetchall()
    if not rows:
        return
    lat = sorted(r["ext_ms"] for r in rows if r["ext_ms"] is not None)
    p95 = lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))] if lat else None
    day_start = datetime.fromisoformat(day)
    day_end = day_start + timedelta(days=1)
    minutes, count = 0.0, 0
    for o in conn.execute("SELECT start, end FROM outages WHERE start < ? AND (end IS NULL OR end >= ?)",
                          (day_end.isoformat(), day_start.isoformat())):
        s = max(datetime.fromisoformat(o["start"]), day_start)
        e = min(datetime.fromisoformat(o["end"]) if o["end"] else day_end, day_end)
        if e > s:
            minutes += (e - s).total_seconds() / 60
            count += 1
    conn.execute(
        "INSERT OR REPLACE INTO internet_daily (day, checks, uptime_pct, avg_ms, p95_ms, outages, outage_minutes)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (day, len(rows), round(100 * sum(r["up"] for r in rows) / len(rows), 2),
         round(sum(lat) / len(lat), 1) if lat else None, p95, count, round(minutes, 1)),
    )


def summarise_devices(conn, day: str) -> None:
    """Online minutes per device from online/offline transitions."""
    day_start = datetime.fromisoformat(day)
    day_end = day_start + timedelta(days=1)
    macs = [r[0] for r in conn.execute("SELECT mac FROM devices WHERE first_seen < ?", (day_end.isoformat(),))]
    for mac in macs:
        before = conn.execute(
            "SELECT event FROM device_events WHERE mac = ? AND ts < ? AND event IN ('online','offline')"
            " ORDER BY ts DESC, id DESC LIMIT 1", (mac, day_start.isoformat())).fetchone()
        online_since = day_start if before and before["event"] == "online" else None
        total = 0.0
        for ev in conn.execute(
                "SELECT ts, event FROM device_events WHERE mac = ? AND ts >= ? AND ts < ? AND event IN ('online','offline')"
                " ORDER BY ts, id", (mac, day_start.isoformat(), day_end.isoformat())):
            t = datetime.fromisoformat(ev["ts"])
            if ev["event"] == "online" and online_since is None:
                online_since = t
            elif ev["event"] == "offline" and online_since is not None:
                total += (t - online_since).total_seconds()
                online_since = None
        if online_since is not None:
            total += (day_end - online_since).total_seconds()
        conn.execute("INSERT OR REPLACE INTO device_daily (mac, day, online_minutes) VALUES (?, ?, ?)",
                     (mac, day, round(total / 60, 1)))


def summarise_nodes(conn, day: str) -> None:
    for r in conn.execute(
            "SELECT mac, COUNT(*) AS n, AVG(CASE WHEN status = 'connected' THEN 1.0 ELSE 0 END) AS conn_pct,"
            " AVG(level_2g) AS l2, AVG(level_5g) AS l5 FROM node_samples WHERE substr(ts, 1, 10) = ? GROUP BY mac",
            (day,)).fetchall():
        conn.execute(
            "INSERT OR REPLACE INTO node_daily (mac, day, samples, connected_pct, avg_level_2g, avg_level_5g)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (r["mac"], day, r["n"], round(100 * r["conn_pct"], 1),
             None if r["l2"] is None else round(r["l2"], 2), None if r["l5"] is None else round(r["l5"], 2)),
        )


PURGE = {
    "internet_checks": "ts",
    "device_events": "ts",
    "node_samples": "ts",
    "node_events": "ts",
    "deco_health": "ts",
    "usage_hourly": "hour",
}


def run_rollup(conn, retention_days: int, today: date | None = None) -> dict:
    today = today or date.today()
    done = {"internet": 0, "devices": 0, "nodes": 0}
    for day in _days_pending(conn, "internet_daily", "SELECT DISTINCT substr(ts,1,10) FROM internet_checks", today):
        summarise_internet(conn, day)
        done["internet"] += 1
    for day in _days_pending(conn, "device_daily", "SELECT DISTINCT substr(ts,1,10) FROM device_events", today):
        summarise_devices(conn, day)
        done["devices"] += 1
    for day in _days_pending(conn, "node_daily", "SELECT DISTINCT substr(ts,1,10) FROM node_samples", today):
        summarise_nodes(conn, day)
        done["nodes"] += 1

    cutoff = (today - timedelta(days=retention_days)).isoformat()
    purged = {}
    for table, col in PURGE.items():
        # 'new' device events are kept forever: they record when a device first appeared.
        extra = " AND event != 'new'" if table == "device_events" else ""
        purged[table] = conn.execute(f"DELETE FROM {table} WHERE {col} < ?{extra}", (cutoff,)).rowcount
    conn.execute("DELETE FROM commands WHERE finished_at IS NOT NULL AND finished_at < ?", (cutoff,))
    done["purged"] = purged
    log.info("Rollup done: %s", done)
    return done
