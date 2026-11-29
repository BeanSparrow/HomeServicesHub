from datetime import timedelta

from .. import data

TOOL = {
    "description": (
        "Internet health: whether the connection is up now, latest latency to the router / internet / DNS, "
        "uptime % over 24 h, 7 d and 90 d, any ongoing outage, and recent outages (with whether they were on the "
        "ISP side or inside the house)."
    ),
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    conn, now = ctx.conn, ctx.now
    net = data.internet_now(conn, now)
    last = net["last"] or {}
    return {
        "up": net["up"],
        "checked_at": last.get("ts"),
        "latency_ms": {"router": last.get("gw_ms"), "internet": last.get("ext_ms"), "dns": last.get("dns_ms")},
        "avg_internet_latency_24h_ms": net["avg_ms_24h"],
        "uptime_pct": {
            "24h": net["uptime_24h"],
            "7d": data.uptime(conn, now - timedelta(days=7)),
            "90d": data.uptime(conn, now - timedelta(days=90)),
        },
        "ongoing_outage": net["outage"],
        "recent_outages": [
            {"start": o["start"], "end": o["end"], "duration_s": o["duration_s"],
             "where": "ISP side" if o["cause"] == "upstream" else "inside the house"}
            for o in data.outages(conn, limit=10)
        ],
    }
