"""One container: image, start time, exit code, health-check output, CPU and memory summary."""
from datetime import timedelta

from ..docker import DockerError, health_log, started_at
from . import ToolError
from ._resolve import docker, resolve

TOOL = {
    "description": (
        "Details for one Home Services Hub container: image, state, start time, exit code, out-of-memory flag, "
        "restart policy and count, the last health-check results (with their output), and CPU / memory average "
        "and peak over the last hour and 24 hours. `container` is the full name (e.g. hsh-network-network-1) "
        "or a unique service name (e.g. network)."
    ),
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {"container": {"type": "string", "maxLength": 128}},
        "required": ["container"],
        "additionalProperties": False,
    },
}


def _mb(v):
    return round(v / 1048576, 1) if v is not None else None


def _summary(conn, name, since):
    r = conn.execute(
        "SELECT AVG(cpu_pct), MAX(cpu_pct), AVG(mem_bytes), MAX(mem_bytes), COUNT(*) FROM samples"
        " WHERE name = ? AND ts >= ?", (name, since)).fetchone()
    if not r[4]:
        return None
    return {"samples": r[4], "cpu_avg_pct": round(r[0], 2) if r[0] is not None else None, "cpu_max_pct": r[1],
            "memory_avg_mb": _mb(r[2]), "memory_max_mb": _mb(r[3])}


def run(args, ctx):
    c = resolve(ctx, args["container"])
    try:
        ins = docker(ctx).inspect(c["id"])
    except DockerError as exc:
        raise ToolError(str(exc), exc.status)
    st = ins.get("State") or {}
    hc = ins.get("HostConfig") or {}
    since_1h = (ctx.now - timedelta(hours=1)).isoformat(timespec="seconds")
    since_24h = (ctx.now - timedelta(hours=24)).isoformat(timespec="seconds")
    return {
        "name": c["name"], "stack": c["stack"], "service": c["service"], "image": c["image"],
        "state": st.get("Status"), "health": (st.get("Health") or {}).get("Status"),
        "started_at": started_at(ins), "exit_code": st.get("ExitCode"), "oom_killed": bool(st.get("OOMKilled")),
        "error": st.get("Error") or None,
        "restart_policy": (hc.get("RestartPolicy") or {}).get("Name"), "restarts": ins.get("RestartCount", 0),
        "health_checks": health_log(ins, 5),
        "last_hour": _summary(ctx.conn, c["name"], since_1h),
        "last_24h": _summary(ctx.conn, c["name"], since_24h),
    }
