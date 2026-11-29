"""Example PROTECTED tool: only runs after a household member approves it on the hub.

The gateway passes context.approved_by; the registry refuses protected calls without it.
"""

TOOL = {
    "description": "Delete all taps from the shared counter. Protected: needs approval on the hub.",
    "tier": "protected",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    count = ctx.conn.execute("SELECT COUNT(*) FROM taps").fetchone()[0]
    ctx.conn.execute("DELETE FROM taps")
    ctx.conn.commit()
    return {"cleared": count, "approved_by": ctx.approved_by}
