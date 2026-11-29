from .. import data

TOOL = {
    "description": "Recent internet speed test results (download/upload Mbps, ping, jitter, server), newest first.",
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {"limit": {"type": "integer", "minimum": 1, "maximum": 100, "description": "Default 10."}},
        "additionalProperties": False,
    },
}


def run(args, ctx):
    tests = data.speedtests(ctx.conn, limit=args.get("limit") or 10)
    keys = ("ts", "status", "down_mbps", "up_mbps", "ping_ms", "jitter_ms", "server", "requested_by", "error")
    return {"tests": [{k: t[k] for k in keys} for t in tests]}
