"""Read models for the web UI + module contract (alerts, health, widget).

Everything here takes an open sqlite3 connection (row_factory=Row) and `now`, so it is testable.
The collector is the writer; the web app only writes user metadata and queued commands.
"""
from __future__ import annotations

from datetime import datetime, timedelta

GENERIC_HOSTNAMES = {"network device", "wlan0", "unknown", ""}
DEVICE_TYPES = ["phone", "tablet", "pc", "laptop", "tv", "streaming", "speaker", "camera", "smart home",
                "appliance", "printer", "console", "watch", "network", "other"]

STALE_COLLECTOR_S = 120
DECO_DEGRADED_FAILURES = 4       # ~2 min of failed 30 s polls
WLAN_UNVERIFIED_S = 600


def iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def clock(dt: datetime) -> str:
    """'3:05 PM' (portable: no %-I)."""
    return dt.strftime("%I:%M %p").lstrip("0")


def parse(ts: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(ts) if ts else None
    except ValueError:
        return None


# ---------- devices ----------

def display_name(d) -> str:
    if d["name"]:
        return d["name"]
    host = (d["hostname"] or "").strip()
    if host and host.lower() not in GENERIC_HOSTNAMES:
        return host
    if d["vendor"]:
        return f"{d['vendor']} device"
    return host or d["mac"]


def device_rows(conn) -> list[dict]:
    rows = conn.execute("SELECT * FROM devices ORDER BY online DESC, known ASC, COALESCE(name, hostname, mac)").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["display"] = display_name(r)
        out.append(d)
    return out


def device_counts(devices: list[dict]) -> dict:
    return {
        "all": len(devices),
        "online": sum(d["online"] for d in devices),
        "offline": sum(not d["online"] for d in devices),
        "new": sum(not d["known"] for d in devices),
        "2g": sum(d["online"] and d["band"] == "2g" for d in devices),
        "5g": sum(d["online"] and d["band"] == "5g" for d in devices),
        "wired": sum(d["online"] and d["band"] == "wired" for d in devices),
        "private": sum(bool(d["private_mac"]) for d in devices),
    }


def device_detail(conn, mac: str, now: datetime) -> dict | None:
    row = conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    d["display"] = display_name(row)
    d["events"] = [dict(e) for e in conn.execute(
        "SELECT ts, event, detail FROM device_events WHERE mac = ? ORDER BY id DESC LIMIT 40", (mac,))]
    since = (now - timedelta(hours=24)).strftime("%Y-%m-%dT%H")
    usage = conn.execute(
        "SELECT hour, samples, sum_down, sum_up, max_down FROM usage_hourly WHERE mac = ? AND hour >= ? ORDER BY hour",
        (mac, since)).fetchall()
    d["usage"] = [[u["hour"] + ":00:00", round(u["sum_down"] / u["samples"], 1) if u["samples"] else 0] for u in usage]
    d["usage_up"] = [[u["hour"] + ":00:00", round(u["sum_up"] / u["samples"], 1) if u["samples"] else 0] for u in usage]
    d["online_7d"] = [dict(r) for r in conn.execute(
        "SELECT day, online_minutes FROM device_daily WHERE mac = ? ORDER BY day DESC LIMIT 7", (mac,))]
    return d


# ---------- nodes / wifi / deco ----------

def nodes(conn) -> list[dict]:
    rows = [dict(r) for r in conn.execute("SELECT * FROM nodes ORDER BY role = 'master' DESC, name")]
    names = {r["mac"]: r["name"] for r in rows}
    for r in rows:
        r["parent_name"] = names.get(r["parent_mac"])
        r["healthy"] = bool(r["online"] and r["status"] == "connected" and r["inet_status"] == "online")
    return rows


def wifi(conn, now: datetime) -> dict:
    row = conn.execute("SELECT * FROM wifi_state ORDER BY id DESC LIMIT 1").fetchone()
    status = job_status(conn).get("deco_wlan")
    last_ok = parse(status["last_ok"]) if status else None
    fresh = bool(last_ok and (now - last_ok).total_seconds() <= WLAN_UNVERIFIED_S)
    state = {"host_2g": None, "host_5g": None, "guest_2g": None, "guest_5g": None, "iot": None, "since": None}
    if row:
        state.update({k: row[k] for k in ("host_2g", "host_5g", "guest_2g", "guest_5g", "iot")}, since=row["ts"])
    guest_vals = [state["guest_2g"], state["guest_5g"]]
    if any(v == 1 for v in guest_vals):
        guest = "on"                      # ON is reported even if stale: never hide it
    elif fresh and all(v == 0 for v in guest_vals):
        guest = "off"
    else:
        guest = "unverified"
    state.update(guest=guest, verified_at=status["last_ok"] if status else None)
    return state


def deco_health(conn) -> dict | None:
    row = conn.execute("SELECT * FROM deco_health ORDER BY ts DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def job_status(conn) -> dict:
    return {r["job"]: dict(r) for r in conn.execute("SELECT * FROM collector_status")}


def kv(conn) -> dict:
    return {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM kv")}


# ---------- internet ----------

def internet_now(conn, now: datetime) -> dict:
    last = conn.execute("SELECT * FROM internet_checks ORDER BY ts DESC LIMIT 1").fetchone()
    outage = conn.execute("SELECT * FROM outages WHERE end IS NULL ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "last": dict(last) if last else None,
        "up": bool(last["up"]) if last else None,
        "outage": dict(outage) if outage else None,
        "uptime_24h": uptime(conn, now - timedelta(hours=24)),
        "avg_ms_24h": _scalar(conn, "SELECT ROUND(AVG(ext_ms), 1) FROM internet_checks WHERE ts >= ?",
                              iso(now - timedelta(hours=24))),
    }


def uptime(conn, since: datetime) -> float | None:
    """Uptime % since a time. Uses raw checks (90 d retention) plus daily summaries for older days."""
    row = conn.execute("SELECT COUNT(*) AS n, SUM(up) AS up FROM internet_checks WHERE ts >= ?", (iso(since),)).fetchone()
    n, up = row["n"] or 0, row["up"] or 0
    oldest_raw = _scalar(conn, "SELECT MIN(ts) FROM internet_checks")
    if oldest_raw and parse(oldest_raw) > since:
        for d in conn.execute("SELECT checks, uptime_pct FROM internet_daily WHERE day >= ? AND day < ?",
                              (since.date().isoformat(), oldest_raw[:10])):
            n += d["checks"] or 0
            up += (d["checks"] or 0) * (d["uptime_pct"] or 0) / 100
    return round(100 * up / n, 2) if n else None


def latency_series(conn, since: datetime, bucket: str) -> list:
    """bucket: '10min' or 'hour'. Returns [[iso, avg_ext_ms_or_None], ...]."""
    width = 15 if bucket == "10min" else 13
    suffix = "0:00" if bucket == "10min" else ":00:00"
    rows = conn.execute(
        f"SELECT substr(ts, 1, {width}) AS b, AVG(ext_ms) AS ms, MIN(up) AS up FROM internet_checks"
        f" WHERE ts >= ? GROUP BY b ORDER BY b", (iso(since),)).fetchall()
    return [[r["b"] + suffix, round(r["ms"], 1) if r["ms"] is not None and r["up"] else None] for r in rows]


def outages(conn, since: datetime | None = None, limit: int = 20) -> list[dict]:
    if since:
        rows = conn.execute("SELECT * FROM outages WHERE end IS NULL OR end >= ? ORDER BY start DESC LIMIT ?",
                            (iso(since), limit))
    else:
        rows = conn.execute("SELECT * FROM outages ORDER BY start DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def speedtests(conn, limit: int = 30) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM speedtests ORDER BY id DESC LIMIT ?", (limit,))]


def pending_command(conn, ctype: str) -> dict | None:
    row = conn.execute("SELECT * FROM commands WHERE type = ? AND status IN ('queued', 'running') ORDER BY id DESC LIMIT 1",
                       (ctype,)).fetchone()
    return dict(row) if row else None


def deco_series(conn, since: datetime) -> dict:
    rows = conn.execute("SELECT ts, cpu, mem FROM deco_health WHERE ts >= ? ORDER BY ts", (iso(since),)).fetchall()
    return {"cpu": [[r["ts"], None if r["cpu"] is None else round(r["cpu"] * 100, 1)] for r in rows],
            "mem": [[r["ts"], None if r["mem"] is None else round(r["mem"] * 100, 1)] for r in rows]}


def _scalar(conn, sql, *args):
    row = conn.execute(sql, args).fetchone()
    return row[0] if row else None


# ---------- contract: alerts / health / widget ----------

def collector_state(conn, now: datetime) -> dict:
    jobs = job_status(conn)
    last_runs = [parse(j["last_run"]) for j in jobs.values() if j["last_run"]]
    newest = max(last_runs) if last_runs else None
    deco_fail = max((jobs.get(j, {}).get("consecutive_failures") or 0) for j in ("deco_clients", "deco_nodes"))
    return {
        "stale": newest is None or (now - newest).total_seconds() > STALE_COLLECTOR_S,
        "last_run": iso(newest) if newest else None,
        "deco_failing": deco_fail >= DECO_DEGRADED_FAILURES,
        "deco_error": (jobs.get("deco_clients") or {}).get("last_error"),
    }


def alerts(conn, now: datetime) -> list[dict]:
    out = []
    net = internet_now(conn, now)
    if net["outage"]:
        since = parse(net["outage"]["start"])
        where = "ISP side" if net["outage"]["cause"] == "upstream" else "inside the house"
        out.append({"level": "crit", "link": "internet",
                    "text": f"Internet down since {clock(since)} ({where})"})
    for n in nodes(conn):
        if not n["online"]:
            out.append({"level": "crit", "text": f"Deco {n['name']} is offline", "link": "./"})
        elif n["status"] != "connected" or n["inet_status"] != "online":
            out.append({"level": "crit", "text": f"Deco {n['name']}: {n['status']}, internet {n['inet_status']}",
                        "link": "./"})
    w = wifi(conn, now)
    if w["guest"] == "on":
        out.append({"level": "crit", "text": "Guest Wi-Fi is ON (should be off)", "link": "system"})
    elif w["guest"] == "unverified":
        out.append({"level": "warn", "text": "Guest Wi-Fi state unverified", "link": "system"})
    new = _scalar(conn, "SELECT COUNT(*) FROM devices WHERE known = 0") or 0
    if new:
        out.append({"level": "warn", "text": f"{new} new device{'s' if new != 1 else ''} to review",
                    "link": "devices?filter=new"})
    cs = collector_state(conn, now)
    if cs["stale"]:
        out.append({"level": "warn", "text": "Network collector is not running", "link": "system"})
    elif cs["deco_failing"]:
        out.append({"level": "warn", "text": "Can't reach the Deco (retrying)", "link": "system"})
    return out


def health(conn, now: datetime) -> dict:
    cs = collector_state(conn, now)
    if cs["stale"]:
        return {"status": "degraded", "detail": "collector not running"}
    if cs["deco_failing"]:
        return {"status": "degraded", "detail": f"Deco unreachable: {cs['deco_error'] or ''}"[:120]}
    return {"status": "ok", "detail": ""}


def widget(conn, now: datetime) -> dict:
    net = internet_now(conn, now)
    ns = nodes(conn)
    w = wifi(conn, now)
    devs = device_counts(device_rows(conn))
    if net["up"] is None:
        inet = {"label": "Internet", "state": "off", "meta": "No data"}
    elif net["up"]:
        ms = (net["last"] or {}).get("ext_ms")
        inet = {"label": "Internet", "state": "ok", "meta": f"{ms:.0f} ms" if ms is not None else "Up"}
    else:
        inet = {"label": "Internet", "state": "crit", "meta": "Down"}
    healthy = sum(n["healthy"] for n in ns)
    mesh_state = "off" if not ns else ("ok" if healthy == len(ns) else "crit")
    guest_state = {"off": ("ok", "Off"), "on": ("crit", "ON"), "unverified": ("warn", "Unverified")}[w["guest"]]
    return {"type": "status", "items": [
        inet,
        {"label": "Mesh", "state": mesh_state, "meta": f"{healthy}/{len(ns)} nodes" if ns else "No data"},
        {"label": "Devices online", "state": "warn" if devs["new"] else "ok",
         "meta": f"{devs['online']}" + (f" · {devs['new']} new" if devs["new"] else "")},
        {"label": "Guest Wi-Fi", "state": guest_state[0], "meta": guest_state[1]},
    ]}
