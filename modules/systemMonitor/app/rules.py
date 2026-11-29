"""Dashboard alert rules over the sampler snapshot and recent samples. No Docker calls."""
from __future__ import annotations

from datetime import datetime, timedelta

# Exit codes from a planned stop: 0 (clean) and 143 (SIGTERM). Anything else is unexpected.
PLANNED_EXIT = {0, 143}
LOOP_WINDOW_MIN = 15
LOOP_RESTARTS = 2


def restart_deltas(conn, now: datetime) -> dict[str, int]:
    """How much each container's restart count rose in the last LOOP_WINDOW_MIN minutes."""
    since = (now - timedelta(minutes=LOOP_WINDOW_MIN)).isoformat(timespec="seconds")
    rows = conn.execute("SELECT name, MAX(restarts) - MIN(restarts) FROM samples WHERE ts >= ? GROUP BY name",
                        (since,)).fetchall()
    return {r[0]: int(r[1] or 0) for r in rows}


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
