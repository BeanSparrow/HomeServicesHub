"""Built-in: which hub modules are online and how many tools each offers."""
from ..registry import allowed, level_for

TOOL = {
    "description": "List the hub's online modules (e.g. network) with their status and how many tools you can use in each.",
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    catalog = ctx.upstream.catalog()
    out = []
    for m in ctx.upstream.modules():
        level = level_for(ctx.client, ctx.grants, m["id"])
        usable = [t["name"] for t in catalog.values() if t["module"] == m["id"] and allowed(level, t["tier"])]
        out.append({"module": m["id"], "name": m["name"], "status": m["status"], "your_access": level,
                    "tools_available": len(usable), "tools_total": m["tools"], "error": m["error"]})
    return {"modules": out}
