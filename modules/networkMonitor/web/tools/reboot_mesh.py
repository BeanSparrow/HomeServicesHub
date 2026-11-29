from .. import actions

TOOL = {
    "description": (
        "Reboot the WHOLE Deco mesh (every unit). Wi-Fi drops for the whole house for about 2-3 minutes. "
        "Protected: a household member must approve the request on the hub before it runs."
    ),
    "tier": "protected",
    "input_schema": {
        "type": "object",
        "properties": {"reason": {"type": "string", "maxLength": 200, "description": "Why the reboot is needed (shown to the approver)."}},
        "additionalProperties": False,
    },
}


def run(args, ctx):
    cid, _ = actions.queue_command(ctx.conn, "reboot", ctx.approved_by, ctx.now, reuse_pending=False)
    return {"queued": True, "command_id": cid, "approved_by": ctx.approved_by, "requested_by": ctx.client,
            "note": "The mesh restarts within a few seconds; expect 2-3 minutes without Wi-Fi."}
