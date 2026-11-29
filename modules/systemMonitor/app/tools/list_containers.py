"""List every Home Services Hub container with its state and resource use."""
from ..views import merged

TOOL = {
    "description": (
        "List every Home Services Hub Docker container (hub and modules), grouped by stack: state "
        "(running/exited/restarting), health-check result, start time, automatic restart count, "
        "CPU % of the whole machine and memory. Use this first when something on the hub seems broken."
    ),
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    containers, error = merged(ctx.app)
    snap = ctx.app.extensions["sampler"].peek()
    return {
        "docker_error": error,
        "stats_sampled_at": snap.get("at"),
        "containers": [{
            "name": c["name"], "stack": c["stack"], "service": c["service"], "state": c["state"],
            "health": c.get("health"), "started_at": c.get("started_at"), "restarts": c.get("restarts", 0),
            "exit_code": c.get("exit_code") if c["state"] != "running" else None,
            "cpu_pct": c.get("cpu_pct"),
            "memory_mb": round(c["mem_bytes"] / 1048576, 1) if c.get("mem_bytes") is not None else None,
        } for c in containers],
    }
