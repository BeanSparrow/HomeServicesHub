from .. import actions

TOOL = {
    "description": (
        "Permanently delete a device's name, notes and history. If it is still on the network it reappears as new. "
        "Protected: a household member must approve the request on the hub before it runs. Requires the exact MAC."
    ),
    "tier": "protected",
    "input_schema": {
        "type": "object",
        "properties": {"mac": {"type": "string", "description": "aa:bb:cc:dd:ee:ff"}},
        "required": ["mac"],
        "additionalProperties": False,
    },
}


def run(args, ctx):
    mac = args["mac"].strip().lower().replace("-", ":")
    name = actions.forget_device(ctx.conn, mac)
    return {"forgotten": name, "mac": mac, "approved_by": ctx.approved_by}
