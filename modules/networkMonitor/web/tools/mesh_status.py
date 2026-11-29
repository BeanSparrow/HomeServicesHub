from .. import data

TOOL = {
    "description": (
        "Deco mesh status: each unit (name, role, connected/online state, backhaul signal bars per band, uplink "
        "unit, firmware, IP), the Wi-Fi networks (main / guest / IoT on or off — guest must stay off) and the "
        "main Deco's CPU and memory load."
    ),
    "tier": "read",
    "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
}


def run(args, ctx):
    conn = ctx.conn
    wifi = data.wifi(conn, ctx.now)
    deco = data.deco_health(conn) or {}
    return {
        "nodes": [
            {"name": n["name"], "role": "main" if n["role"] == "master" else "satellite", "healthy": n["healthy"],
             "online": bool(n["online"]), "status": n["status"], "internet": n["inet_status"],
             "backhaul_bars": None if n["role"] == "master" else {"2.4GHz": n["level_2g"], "5GHz": n["level_5g"]},
             "uplink": n["parent_name"], "model": n["model"], "firmware": n["fw"], "ip": n["ip"], "last_seen": n["last_seen"]}
            for n in data.nodes(conn)
        ],
        "wifi": {
            "main": {"2.4GHz": wifi["host_2g"], "5GHz": wifi["host_5g"]},
            "guest": {"2.4GHz": wifi["guest_2g"], "5GHz": wifi["guest_5g"]},
            "iot": wifi["iot"],
            "guest_check": wifi["guest"],  # off / on / unverified
            "verified_at": wifi["verified_at"],
        },
        "deco_load": {"cpu_pct": None if deco.get("cpu") is None else round(deco["cpu"] * 100, 1),
                      "mem_pct": None if deco.get("mem") is None else round(deco["mem"] * 100, 1),
                      "at": deco.get("ts")},
    }
