"""Pure parsers: raw Deco / tool output -> plain dicts. No I/O, fully unit-tested.

Raw shapes were captured from a Deco X55 (hw 1.30, fw 1.2.10) in Access Point mode.
"""
from __future__ import annotations

import base64
import binascii
import json
import re

BANDS = {"band2_4": "2g", "band5": "5g", "band5_1": "5g", "band5_2": "5g", "band6": "6g"}


# ---------- generic ----------

def norm_mac(mac: str | None) -> str | None:
    if not mac:
        return None
    hexdigits = re.sub(r"[^0-9a-fA-F]", "", str(mac))
    if len(hexdigits) != 12:
        return None
    return ":".join(hexdigits[i:i + 2] for i in range(0, 12, 2)).lower()


def is_private_mac(mac: str | None) -> bool:
    """Locally administered bit set means a randomized/private MAC (phones, watches, etc.)."""
    try:
        return bool(int(mac.split(":")[0], 16) & 0x02)
    except (AttributeError, ValueError, IndexError):
        return False


def decode_name(value: str | None) -> str | None:
    """Deco client names are base64 encoded; fall back to the raw value."""
    if not value:
        return None
    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
        return decoded.strip() or None
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return str(value).strip() or None


def _int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _flag(value) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        return 1 if value.strip().lower() in {"1", "true", "on", "yes"} else 0
    return 1 if value else 0


# ---------- Deco ----------

def parse_clients(raw: dict | None) -> list[dict]:
    """admin/client?form=client_list -> online clients."""
    out = []
    for item in (raw or {}).get("client_list") or []:
        if not item.get("online", True):
            continue
        mac = norm_mac(item.get("mac"))
        if not mac:
            continue
        wired = item.get("wire_type") == "wired"
        out.append({
            "mac": mac,
            "ip": item.get("ip") or None,
            "hostname": decode_name(item.get("name")),
            "band": "wired" if wired else BANDS.get(item.get("connection_type"), item.get("connection_type")),
            "network": item.get("interface") or "main",
            "client_type": item.get("client_type"),
            "down": _int(item.get("down_speed")),
            "up": _int(item.get("up_speed")),
        })
    return out


def parse_nodes(raw: dict | None) -> list[dict]:
    """admin/device?form=device_list -> mesh units."""
    out = []
    for item in (raw or {}).get("device_list") or []:
        mac = norm_mac(item.get("mac"))
        if not mac:
            continue
        level = item.get("signal_level") or {}
        bands = item.get("connection_type") or []
        if isinstance(bands, str):
            bands = [bands]
        role = item.get("role")
        out.append({
            "mac": mac,
            "name": item.get("nickname"),  # plain text on X55 (verified); custom_nickname format unverified
            "model": item.get("device_model"),
            "role": role,
            "ip": item.get("device_ip"),
            "fw": item.get("software_ver"),
            "hw": item.get("hardware_ver"),
            "parent_mac": norm_mac(item.get("previous")) if role != "master" else None,
            "backhaul_bands": ",".join(sorted({BANDS.get(b, b) for b in bands})) or None,
            "status": item.get("group_status"),
            "inet_status": item.get("inet_status"),
            # The master has no uplink; it reports 0/0, which is not a real reading.
            "level_2g": _int(level.get("band2_4")) if role != "master" else None,
            "level_5g": _int(level.get("band5")) if role != "master" else None,
        })
    return out


def parse_wlan(raw: dict | None) -> dict:
    """admin/wireless?form=wlan -> enable flags. Missing values are None (unknown), never 0."""
    raw = raw or {}

    def get(band: str, net: str):
        return _flag(((raw.get(band) or {}).get(net) or {}).get("enable"))

    return {
        "host_2g": get("band2_4", "host"),
        "host_5g": get("band5_1", "host"),
        "guest_2g": get("band2_4", "guest"),
        "guest_5g": get("band5_1", "guest"),
        "iot": _flag(((raw.get("iot") or {}).get("host") or {}).get("enable")),
    }


def guest_state(wlan: dict) -> str:
    """'on' if any guest band is enabled, 'off' if all reported off, else 'unknown'."""
    values = [wlan.get("guest_2g"), wlan.get("guest_5g")]
    if any(v == 1 for v in values):
        return "on"
    if values and all(v == 0 for v in values):
        return "off"
    return "unknown"


def parse_performance(raw: dict | None) -> dict:
    raw = raw or {}

    def num(v):
        try:
            return round(float(v), 3)
        except (TypeError, ValueError):
            return None

    return {"cpu": num(raw.get("cpu_usage")), "mem": num(raw.get("mem_usage"))}


# ---------- LAN scan tools ----------

_ARP_LINE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F:]{17})\b")


def parse_arp_scan(text: str) -> list[dict]:
    """`arp-scan --plain` lines: '<ip>\\t<mac>\\t<vendor>'."""
    seen, out = set(), []
    for line in text.splitlines():
        m = _ARP_LINE.match(line.strip())
        if not m:
            continue
        mac = norm_mac(m.group(2))
        if mac and mac not in seen:
            seen.add(mac)
            out.append({"ip": m.group(1), "mac": mac})
    return out


def parse_fping(text: str) -> list[str]:
    """`fping -a` prints one alive IP per line."""
    ips = []
    for line in text.splitlines():
        token = line.strip().split(" ")[0]
        if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", token):
            ips.append(token)
    return ips


# ---------- speedtest ----------

def parse_speedtest(text: str) -> dict:
    """Ookla CLI `-f json` -> speedtests row values. Bandwidth is bytes/s."""
    data = json.loads(text)
    if data.get("type") not in (None, "result"):
        raise ValueError(f"unexpected speedtest output type: {data.get('type')}")

    def mbps(section):
        bw = (data.get(section) or {}).get("bandwidth")
        return round(bw * 8 / 1_000_000, 2) if isinstance(bw, (int, float)) else None

    server = data.get("server") or {}
    ping = data.get("ping") or {}
    return {
        "down_mbps": mbps("download"),
        "up_mbps": mbps("upload"),
        "ping_ms": ping.get("latency"),
        "jitter_ms": ping.get("jitter"),
        "server": ", ".join(x for x in (server.get("name"), server.get("location")) if x) or None,
        "isp": data.get("isp"),
        "result_url": (data.get("result") or {}).get("url"),
    }
