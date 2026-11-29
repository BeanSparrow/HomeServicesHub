from .. import data
from . import ToolError

TOOL = {
    "description": (
        "Full details for one device: identity (MAC, vendor, reported hostname, private-MAC flag), connection, "
        "user metadata (name, type, owner, notes), recent history (online/offline/IP changes) and traffic over the "
        "last 24 h. Identify it by MAC, or by a name/hostname search that matches exactly one device."
    ),
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {
            "mac": {"type": "string", "description": "aa:bb:cc:dd:ee:ff"},
            "search": {"type": "string", "maxLength": 60, "description": "Used when mac is not given."},
        },
        "additionalProperties": False,
    },
}


def resolve_mac(conn, args) -> str:
    """Shared by tools that target one device: exact MAC, or a search that matches exactly one device."""
    if args.get("mac"):
        return args["mac"].strip().lower().replace("-", ":")
    query = (args.get("search") or "").strip().lower()
    if not query:
        raise ToolError("give either 'mac' or 'search'")
    hits = [d for d in data.device_rows(conn)
            if query in " ".join(str(d[k] or "") for k in ("display", "name", "hostname", "last_ip")).lower()]
    if not hits:
        raise ToolError(f"no device matches '{query}'", 404)
    if len(hits) > 1:
        names = ", ".join(f"{d['display']} ({d['mac']})" for d in hits[:10])
        raise ToolError(f"'{query}' matches {len(hits)} devices: {names}. Use the mac argument.")
    return hits[0]["mac"]


def run(args, ctx):
    mac = resolve_mac(ctx.conn, args)
    d = data.device_detail(ctx.conn, mac, ctx.now)
    if d is None:
        raise ToolError(f"No device with MAC {mac}", 404)
    usage = d.pop("usage")
    d.pop("usage_up")
    d["traffic_24h"] = {
        "hours_with_traffic": sum(1 for _, v in usage if v),
        "peak_hour_avg_down": max((v for _, v in usage), default=0),
        "units": "raw Deco rate units (likely KB/s)",
    }
    d["display_name"] = d.pop("display")
    d["events"] = d["events"][:20]
    return d
