from .. import actions, data
from .get_device import resolve_mac

TOOL = {
    "description": (
        "Update a device's user metadata: friendly name, type, owner (a household member's name), notes, and "
        "whether it is 'known' (reviewed). Only the fields you pass are changed; pass an empty string to clear "
        "name/owner/notes. Identify the device by MAC, or by a search that matches exactly one device."
    ),
    "tier": "write",
    "input_schema": {
        "type": "object",
        "properties": {
            "mac": {"type": "string"},
            "search": {"type": "string", "maxLength": 60},
            "name": {"type": "string", "maxLength": 60},
            "type": {"type": "string", "enum": data.DEVICE_TYPES},
            "owner": {"type": "string", "maxLength": 40},
            "notes": {"type": "string", "maxLength": 500},
            "known": {"type": "boolean"},
        },
        "additionalProperties": False,
    },
}


def run(args, ctx):
    mac = resolve_mac(ctx.conn, args)
    fields = {k: args[k] for k in ("name", "type", "owner", "notes", "known") if k in args}
    return {"updated": actions.update_device(ctx.conn, mac, **fields), "by": ctx.client}
