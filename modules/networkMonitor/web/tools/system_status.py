from .. import data

TOOL = {
    "description": (
        "Health of the network collector (the background service that polls the Deco and pings the internet): "
        "whether it is running, per-job last run/success/failures and errors, and the current Deco poll interval."
    ),
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    conn = ctx.conn
    state = data.collector_state(conn, ctx.now)
    kv = data.kv(conn)
    return {
        "collector_running": not state["stale"],
        "deco_reachable": not state["deco_failing"],
        "last_activity": state["last_run"],
        "deco_poll_seconds": kv.get("deco.poll_seconds"),
        "lan_scan_mode": kv.get("lan_scan.mode"),
        "jobs": [{k: j[k] for k in ("job", "last_run", "last_ok", "consecutive_failures", "runs", "failures",
                                    "duration_ms", "last_error")}
                 for j in sorted(data.job_status(conn).values(), key=lambda j: j["job"])],
    }
