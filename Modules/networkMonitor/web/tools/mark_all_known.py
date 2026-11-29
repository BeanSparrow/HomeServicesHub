from .. import actions

TOOL = {
    "description": "Mark every device that has not been reviewed yet ('new') as known. Returns how many were updated.",
    "tier": "write",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    return {"marked_known": actions.mark_all_known(ctx.conn)}
