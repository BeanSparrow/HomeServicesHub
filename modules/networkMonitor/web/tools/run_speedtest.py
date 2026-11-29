import json
import time

from .. import actions
from . import ToolError

TOOL = {
    "description": (
        "Run an internet speed test (takes ~30 s and briefly saturates the connection) and return download/upload "
        "Mbps and ping. If a test is already running, waits for that one instead of starting another."
    ),
    "tier": "write",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}

WAIT_SECONDS = 75


def run(args, ctx):
    if not ctx.app.config.get("SPEEDTEST_ENABLED"):
        raise ToolError("Speed tests are disabled on this hub (SPEEDTEST_ACCEPT_LICENSE is not true).", 409)
    cid, already = actions.queue_command(ctx.conn, "speedtest", f"mcp:{ctx.client}", ctx.now, reuse_pending=True)
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        row = ctx.conn.execute("SELECT status, result FROM commands WHERE id = ?", (cid,)).fetchone()
        if row and row["status"] in ("done", "failed"):
            if row["status"] == "failed":
                raise ToolError(f"Speed test failed: {(json.loads(row['result'] or '{}')).get('error', 'unknown error')}", 502)
            test = ctx.conn.execute("SELECT * FROM speedtests WHERE status = 'ok' ORDER BY id DESC LIMIT 1").fetchone()
            return {k: test[k] for k in ("ts", "down_mbps", "up_mbps", "ping_ms", "jitter_ms", "server")}
        time.sleep(2)
    return {"status": "still running", "command_id": cid, "joined_existing": already,
            "hint": "Check speedtest_history in a minute for the result."}
