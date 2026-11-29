from .. import data

TOOL = {
    "description": (
        "List devices seen on the home network with their friendly name, MAC, IP, online state, type, owner, "
        "Wi-Fi band and whether they have been reviewed ('known'). Filter by status, band or a search string."
    ),
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["all", "online", "offline", "new"],
                       "description": "'new' = not yet reviewed. Default 'all'."},
            "band": {"type": "string", "enum": ["2g", "5g", "6g", "wired"]},
            "search": {"type": "string", "maxLength": 60,
                       "description": "Case-insensitive match on name, hostname, vendor, IP, MAC, owner or type."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Default 100."},
        },
        "additionalProperties": False,
    },
}

FIELDS = ("mac", "name", "hostname", "vendor", "type", "owner", "last_ip", "band", "network", "online", "known",
          "private_mac", "first_seen", "last_seen")


def run(args, ctx):
    rows = data.device_rows(ctx.conn)
    counts = data.device_counts(rows)
    status, band = args.get("status") or "all", args.get("band")
    query = (args.get("search") or "").strip().lower()

    def keep(d):
        if status == "online" and not d["online"]:
            return False
        if status == "offline" and d["online"]:
            return False
        if status == "new" and d["known"]:
            return False
        if band and d["band"] != band:
            return False
        if query:
            hay = " ".join(str(d[k] or "") for k in ("display", "name", "hostname", "vendor", "last_ip", "mac", "owner", "type"))
            return query in hay.lower()
        return True

    matched = [d for d in rows if keep(d)]
    limit = args.get("limit") or 100
    return {
        "counts": counts,
        "returned": min(len(matched), limit),
        "matched": len(matched),
        "devices": [{"display_name": d["display"], **{k: d[k] for k in FIELDS}} for d in matched[:limit]],
    }
