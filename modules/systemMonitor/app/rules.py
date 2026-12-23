"""Dashboard alert rules over the sampler snapshot and recent samples. No Docker calls."""
from __future__ import annotations

from datetime import datetime, timedelta

# Exit codes from a planned stop: 0 (clean) and 143 (SIGTERM). Anything else is unexpected.
PLANNED_EXIT = {0, 143}
LOOP_WINDOW_MIN = 15
LOOP_RESTARTS = 2
STEADY_MIN = 5            # no restart for this long means it has recovered


def restart_deltas(conn, now: datetime) -> dict[str, int]:
    """Restarts of each container in the last LOOP_WINDOW_MIN minutes, or 0 once it has been steady for STEADY_MIN.

    Docker counts from 0 again when a container is replaced or started by hand, so a drop in the count
    means a fresh start: whatever happened before it no longer matters.
    """
    since = (now - timedelta(minutes=LOOP_WINDOW_MIN)).isoformat(timespec="seconds")
    steady = (now - timedelta(minutes=STEADY_MIN)).isoformat(timespec="seconds")
    last, count, latest = {}, {}, {}
    for name, ts, restarts in conn.execute("SELECT name, ts, restarts FROM samples WHERE ts >= ? ORDER BY id", (since,)):
        before = last.get(name, restarts)
        if restarts < before:
            count[name], before = 0, 0
        if restarts > before:
            count[name] = count.get(name, 0) + restarts - before
            latest[name] = ts
        last[name] = restarts
    return {name: count.get(name, 0) if latest.get(name, "") > steady else 0 for name in last}


def problems(snap: dict, deltas: dict[str, int]) -> list[dict]:
    """[{level, name, text}] for each container that needs attention."""
    out = []
    for c in snap.get("containers") or []:
        label = f"{c['stack']} · {c['service']}"
        if c.get("health") == "unhealthy":
            out.append({"level": "crit", "name": c["name"], "text": f"{label} is unhealthy"})
        elif c.get("state") == "restarting":
            out.append({"level": "crit", "name": c["name"], "text": f"{label} keeps restarting"})
        elif c.get("state") in ("exited", "dead") and (c.get("oom") or c.get("exit_code") not in PLANNED_EXIT):
            why = "out of memory" if c.get("oom") else f"exit code {c.get('exit_code')}"
            out.append({"level": "crit", "name": c["name"], "text": f"{label} stopped unexpectedly ({why})"})
        elif deltas.get(c["name"], 0) >= LOOP_RESTARTS:
            out.append({"level": "warn", "name": c["name"],
                        "text": f"{label} restarted {deltas[c['name']]} times in {LOOP_WINDOW_MIN} min"})
    return out


def alerts(snap: dict, deltas: dict[str, int], fresh: bool) -> list[dict]:
    """Module-contract alerts (links are relative to the module root)."""
    if snap.get("ok") is False:
        return [{"level": "warn", "text": "System can't read container status from Docker", "link": "./"}]
    if snap.get("at") and not fresh:
        return [{"level": "warn", "text": "Container stats are out of date", "link": "./"}]
    return [{"level": p["level"], "text": p["text"], "link": f"c/{p['name']}"} for p in problems(snap, deltas)]
