"""Recent log lines from one container."""
import time

from ..docker import DockerError
from . import ToolError
from ._resolve import compact, docker, resolve

RANK = {"debug": 0, "info": 1, "warn": 2, "crit": 3}

TOOL = {
    "description": (
        "Read recent log lines from one Home Services Hub container, oldest first. `container` is the full name "
        "(e.g. hsh-network-network-collector-1) or a unique service name (e.g. network-collector). Optional: "
        "`tail` lines (default 100, max 500), `since_minutes` (max 1440), `contains` (case-insensitive text), "
        "`level` 'warn' (warnings and errors) or 'error' (errors only). Each line has a local timestamp and a "
        "best-effort level (info/warn/crit/debug)."
    ),
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {
            "container": {"type": "string", "maxLength": 128},
            "tail": {"type": "integer", "minimum": 1, "maximum": 500},
            "since_minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
            "contains": {"type": "string", "maxLength": 200},
            "level": {"type": "string", "enum": ["any", "warn", "error"]},
        },
        "required": ["container"],
        "additionalProperties": False,
    },
}


def run(args, ctx):
    c = resolve(ctx, args["container"])
    tail = args.get("tail") or 100
    since_ns = None
    if args.get("since_minutes"):
        since_ns = time.time_ns() - args["since_minutes"] * 60 * 1_000_000_000
    needle = (args.get("contains") or "").lower()
    floor = {"warn": 2, "error": 3}.get(args.get("level") or "any", 0)
    filtering = bool(needle or floor)
    try:
        # When filtering, read more so that `tail` matching lines are likely to be found.
        lines = docker(ctx).logs(c["id"], tail=5000 if filtering else tail, since_ns=since_ns)
    except DockerError as exc:
        raise ToolError(str(exc), exc.status)
    if filtering:
        lines = [ln for ln in lines if RANK[ln["level"]] >= floor and (not needle or needle in ln["text"].lower())]
    lines = lines[-tail:]
    return {"container": c["name"], "state": c["state"], "count": len(lines), "lines": [compact(ln) for ln in lines]}
