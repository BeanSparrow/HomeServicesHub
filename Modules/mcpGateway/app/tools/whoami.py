"""Built-in: who is calling and what they may do."""
from ..registry import level_for

TOOL = {
    "description": (
        "Show which hub client you are connected as, its owner, and your access level per module "
        "(none / read / write / protected). Protected tools always need a household member's approval."
    ),
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    modules = [m["id"] for m in ctx.upstream.modules()]
    return {
        "client": ctx.client["name"],
        "owner": ctx.client["owner"],
        "default_level": ctx.client["default_level"],
        "access": {m: level_for(ctx.client, ctx.grants, m) for m in modules},
    }
