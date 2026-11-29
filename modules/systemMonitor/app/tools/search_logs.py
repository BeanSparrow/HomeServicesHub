"""Search every container's recent logs for some text."""
import time
from concurrent.futures import ThreadPoolExecutor

from ..docker import DockerError
from . import ToolError
from ._resolve import compact, docker

TOOL = {
    "description": (
        "Search the recent logs of every Home Services Hub container for text (case-insensitive), newest "
        "matches first. Use it to find where an error or a device name shows up across the hub. Optional: "
        "`since_minutes` (default 60, max 1440) and `max_results` (default 50, max 200)."
    ),
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "maxLength": 200},
            "since_minutes": {"type": "integer", "minimum": 1, "maximum": 1440},
            "max_results": {"type": "integer", "minimum": 1, "maximum": 200},
        },
        "required": ["query"],
        "additionalProperties": False,
    },
}


def run(args, ctx):
    needle = args["query"].strip().lower()
    if not needle:
        raise ToolError("query must not be empty")
    minutes = args.get("since_minutes") or 60
    since_ns = time.time_ns() - minutes * 60 * 1_000_000_000
    limit = args.get("max_results") or 50
    d = docker(ctx)
    try:
        containers = d.containers()
    except DockerError as exc:
        raise ToolError(str(exc), exc.status)

    def scan(c):
        try:
            lines = d.logs(c["id"], tail=5000, since_ns=since_ns)
        except DockerError:
            return c, None
        return c, [dict(compact(ln), container=c["name"], ns=ln["ns"]) for ln in lines if needle in ln["text"].lower()]

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(scan, containers))
    hits = sorted((h for _, hs in results if hs for h in hs), key=lambda h: h["ns"], reverse=True)
    for h in hits:
        h.pop("ns")
    return {
        "query": args["query"], "since_minutes": minutes,
        "searched": [c["name"] for c, hs in results if hs is not None],
        "unreadable": [c["name"] for c, hs in results if hs is None],
        "total_matches": len(hits), "matches": hits[:limit],
    }
