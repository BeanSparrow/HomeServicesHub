"""Example WRITE tool: low-risk change, attributed to the calling MCP client."""
from .. import now_iso, tap_stats

TOOL = {
    "description": "Add taps to the shared counter (1 by default).",
    "tier": "write",
    "input_schema": {
        "type": "object",
        "properties": {"count": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Default 1."}},
        "additionalProperties": False,
    },
}


def run(args, ctx):
    for _ in range(args.get("count") or 1):
        ctx.conn.execute("INSERT INTO taps (ts, user) VALUES (?, ?)", (now_iso(), f"mcp:{ctx.client}"))
    ctx.conn.commit()
    total, today = tap_stats()
    return {"today": today, "total": total}
