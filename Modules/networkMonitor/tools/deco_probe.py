"""Deco X55 probe: M2 spike for networkMonitor.

READ-ONLY. Logs into the main Deco with the local API (tplinkrouterc6u), times each
call, prints what the monitor would see, and logs out. It never reboots or changes settings.

Answers the design's open questions:
  1. Which password the X55 accepts (exit code 3 means login failed).
  2. Which fields come back (clients, mesh nodes, Wi-Fi/guest flags).
  3. How long a full poll takes (--repeat N measures repeated polls for the 30 s interval).

Usage (from networkMonitor/):
  python tools/deco_probe.py                      # one full probe
  python tools/deco_probe.py --save               # also write raw JSON to tools/output/
  python tools/deco_probe.py --repeat 10 --interval 30   # timing test, ~5 min
Config: DECO_HOST / DECO_PASSWORD from the environment or networkMonitor/.env.
If no password is set, you are prompted for it (input is hidden).

Note: Deco allows one admin session at a time. Running this will log out
the Deco phone app if it is open, and vice versa.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # networkMonitor/
OUTPUT_DIR = Path(__file__).resolve().parent / "output"

EXIT_OK, EXIT_CONFIG, EXIT_UNREACHABLE, EXIT_AUTH, EXIT_PARTIAL, EXIT_DROPPED = 0, 1, 2, 3, 4, 5
LOGIN_BACKOFF_S = (10, 30)  # waits between login attempts when the Deco drops the connection


# ---------------------------------------------------------------- config

def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        values[key.strip()] = val.strip().strip('"').strip("'")
    return values


def resolve_config(args) -> tuple[str, str]:
    env_file = load_env_file(ROOT / ".env")
    host = args.host or os.environ.get("DECO_HOST") or env_file.get("DECO_HOST") or ""
    password = os.environ.get("DECO_PASSWORD") or env_file.get("DECO_PASSWORD") or ""
    if not host:
        sys.exit(_fail("DECO_HOST is not set. Add it to networkMonitor/.env or pass --host.", EXIT_CONFIG))
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    if not password:
        if not sys.stdin.isatty():
            sys.exit(_fail("DECO_PASSWORD is not set and no terminal to prompt.", EXIT_CONFIG))
        password = getpass.getpass(f"Deco password for {host} (hidden): ")
    return host.rstrip("/"), password


# ---------------------------------------------------------------- output helpers

def _fail(msg: str, code: int) -> int:
    print(f"\n[FAIL] {msg}")
    return code


def section(title: str):
    print(f"\n=== {title} " + "=" * max(0, 60 - len(title)))


def table(rows: list[dict], cols: list[str]):
    if not rows:
        print("  (none)")
        return
    rows = [{c: ("" if r.get(c) is None else r.get(c)) for c in cols} for r in rows]
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    print("  " + "  ".join(c.ljust(widths[c]) for c in cols))
    print("  " + "  ".join("-" * widths[c] for c in cols))
    for r in rows:
        print("  " + "  ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))


def flag(value) -> str:
    return {True: "ON", False: "off", None: "n/a"}.get(value, str(value))


def private_mac(mac: str) -> bool:
    """Locally administered bit set means a randomized (private) MAC."""
    try:
        return bool(int(mac.replace("-", ":").split(":")[0], 16) & 0x02)
    except (ValueError, IndexError):
        return False


def timed(results: dict, name: str, fn):
    start = time.perf_counter()
    try:
        value = fn()
        results["timings_ms"][name] = round((time.perf_counter() - start) * 1000)
        return value
    except Exception as exc:  # report every failure but keep probing the rest
        results["timings_ms"][name] = round((time.perf_counter() - start) * 1000)
        results["errors"][name] = f"{type(exc).__name__}: {exc}"
        return None


# ---------------------------------------------------------------- serialisers

def node_dict(n) -> dict:
    return {
        "name": n.name, "role": n.role, "model": n.model, "status": n.status,
        "internet": n.internet_status, "ip": n.ipaddr, "mac": n.macaddr,
        "parent_mac": n.parent_macaddr, "fw": n.firmware_version, "hw": n.hardware_version,
        "signal_2g": n.signal_2g, "signal_5g": n.signal_5g,
        "rx_2g": n.rx_rate_2g, "rx_5g": n.rx_rate_5g, "tx_2g": n.tx_rate_2g, "tx_5g": n.tx_rate_5g,
        "wired_ports": n.wired_ports,
    }


def device_dict(d) -> dict:
    mac = d.macaddr
    return {
        "name": d.hostname, "ip": d.ipaddr, "mac": mac,
        "conn": d.type.value if hasattr(d.type, "value") else str(d.type),
        "down": d.down_speed, "up": d.up_speed,
        "private": "yes" if private_mac(mac or "") else "",
    }


def status_dict(s) -> dict:
    return {
        "wan_ip": s.wan_ipv4_addr, "lan_ip": s.lan_ipv4_addr, "gateway": s.wan_ipv4_gateway,
        "conn_type": s.conn_type, "cpu_usage": s.cpu_usage, "mem_usage": s.mem_usage,
        "wifi": {
            "host_2g": s.wifi_2g_enable, "host_5g": s.wifi_5g_enable, "host_6g": s.wifi_6g_enable,
            "guest_2g": s.guest_2g_enable, "guest_5g": s.guest_5g_enable, "guest_6g": s.guest_6g_enable,
        },
        "counts": {
            "total": s.clients_total, "wired": s.wired_total, "wifi": s.wifi_clients_total,
            "guest": s.guest_clients_total, "iot": s.iot_clients_total,
        },
        "devices": [device_dict(d) for d in s.devices],
    }


# ---------------------------------------------------------------- probe

def check_reachable(host: str, timeout: float) -> str | None:
    import requests
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    try:
        requests.get(host, timeout=timeout, verify=False, allow_redirects=True)
        return None
    except requests.RequestException as exc:
        return f"{type(exc).__name__}: {exc}"


def classify_login_error(exc: Exception) -> str:
    """'dropped' = Deco closed/refused the connection (busy or throttling, retry later);
    'stalled' = known firmware hang; 'rejected' = Deco answered and refused the login."""
    import requests
    if isinstance(exc, requests.ConnectionError):
        return "dropped"
    if "timed out" in str(exc).lower() or isinstance(exc, requests.Timeout):
        return "stalled"
    return "rejected"


def login(client, results: dict) -> int:
    """Authorize with backoff on dropped connections. Returns an exit code (EXIT_OK on success)."""
    attempts = len(LOGIN_BACKOFF_S) + 1
    for attempt in range(1, attempts + 1):
        start = time.perf_counter()
        try:
            client.authorize()
            results["timings_ms"]["authorize"] = round((time.perf_counter() - start) * 1000)
            results["errors"].pop("authorize", None)
            return EXIT_OK
        except Exception as exc:
            results["timings_ms"]["authorize"] = round((time.perf_counter() - start) * 1000)
            results["errors"]["authorize"] = f"{type(exc).__name__}: {exc}"
            kind = classify_login_error(exc)
            results["login_failure"] = kind
            if kind == "rejected":
                print(f"  [FAIL] Deco rejected the login: {exc}")
                print("  This usually means a wrong password. The X55 accepted the TP-Link ID password before.")
                print("  Repeated wrong attempts can lock logins for a while.")
                return EXIT_AUTH
            if kind == "stalled":
                print(f"  [FAIL] Login timed out: {exc}")
                print("  Known Deco firmware stall. If it persists, restart the main Deco from the app.")
                return EXIT_DROPPED
            # dropped: not a password problem; back off and retry
            print(f"  [WARN] attempt {attempt}/{attempts}: Deco closed the connection ({type(exc).__name__})")
            if attempt < attempts:
                wait = LOGIN_BACKOFF_S[attempt - 1]
                print(f"         waiting {wait}s before retrying...")
                time.sleep(wait)
    print("  [FAIL] The Deco kept dropping the connection. This is NOT a password problem.")
    print("  It is likely busy or throttling after recent logins. Wait 10-15 min and run again.")
    return EXIT_DROPPED


def make_client(host: str, password: str, timeout: int):
    from tplinkrouterc6u import TPLinkDecoClient
    # Deco serves a self-signed cert if HTTPS is used; LAN only, so don't verify.
    return TPLinkDecoClient(host, password, verify_ssl=False, timeout=timeout)


def full_probe(client, results: dict):
    results["firmware"] = None
    fw = timed(results, "get_firmware", client.get_firmware)
    if fw:
        results["firmware"] = {"model": fw.model, "hw": fw.hardware_version, "fw": fw.firmware_version}
    nodes = timed(results, "get_mesh_nodes", client.get_mesh_nodes)
    results["nodes"] = [node_dict(n) for n in nodes] if nodes is not None else None
    status = timed(results, "get_status", client.get_status)
    results["status"] = status_dict(status) if status is not None else None


RAW_ENDPOINTS = {
    "device_list": ("admin/device?form=device_list", {"operation": "read"}),
    "client_list": ("admin/client?form=client_list", {"operation": "read", "params": {"device_mac": "default"}}),
    "wan_ipv4": ("admin/network?form=wan_ipv4", {"operation": "read"}),
    "performance": ("admin/network?form=performance", {"operation": "read"}),
    "wlan": ("admin/wireless?form=wlan", {"operation": "read"}),
}
SECRET_HINTS = ("password", "passwd", "psk", "key", "secret")


def redact(value):
    """Drop anything that looks like a credential (Wi-Fi passwords live in the wlan read)."""
    if isinstance(value, dict):
        return {k: ("<redacted>" if any(h in k.lower() for h in SECRET_HINTS) else redact(v))
                for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def raw_probe(client, results: dict):
    """Unparsed endpoint responses, to find fields the library doesn't map (read-only)."""
    results["raw"] = {}
    for name, (path, payload) in RAW_ENDPOINTS.items():
        data = timed(results, f"raw:{name}", lambda p=path, d=payload: client.request(p, json.dumps(d)))
        results["raw"][name] = redact(data)
    keys = sorted({k for item in (results["raw"].get("device_list") or {}).get("device_list", []) for k in item})
    if keys:
        section("Raw mesh-node fields (see saved JSON for values)")
        print("  " + ", ".join(keys))


def access_point_note(host: str, lan_ip: str | None) -> str | None:
    """In AP mode the Deco reports its unused default LAN, not the network it sits on."""
    import ipaddress
    from urllib.parse import urlparse
    try:
        host_ip = ipaddress.ip_address(urlparse(host).hostname)
        lan = ipaddress.ip_address(lan_ip) if lan_ip else None
    except ValueError:
        return None
    if lan and ipaddress.ip_network(f"{lan}/24", strict=False) != ipaddress.ip_network(f"{host_ip}/24", strict=False):
        return (f"Deco appears to be in Access Point mode (reports LAN {lan}, but is reached at {host_ip}). "
                "Another router handles DHCP; set SCAN_SUBNET and GATEWAY explicitly.")
    return None


def print_report(results: dict, show_clients: bool):
    section("Timings (ms)")
    for name, ms in results["timings_ms"].items():
        err = results["errors"].get(name)
        print(f"  {name:<16} {ms:>6}  {'ERROR ' + err if err else 'ok'}")

    if results.get("firmware"):
        section("Main unit")
        f = results["firmware"]
        print(f"  {f['model']}  hw {f['hw']}  fw {f['fw']}")

    if results.get("nodes") is not None:
        section(f"Mesh nodes ({len(results['nodes'])})")
        table(results["nodes"], ["name", "role", "model", "status", "internet", "ip", "signal_2g", "signal_5g", "fw"])

    st = results.get("status")
    if st:
        section("WAN / LAN")
        print(f"  WAN {st['wan_ip']}  gateway {st['gateway']}  type {st['conn_type']}  LAN {st['lan_ip']}")
        print(f"  Deco CPU {st['cpu_usage']}  MEM {st['mem_usage']}")
        note = access_point_note(results["host"], st["lan_ip"])
        if note:
            print(f"  [INFO] {note}")

        section("Wi-Fi")
        w = st["wifi"]
        print(f"  Main  : 2.4 GHz {flag(w['host_2g'])}   5 GHz {flag(w['host_5g'])}   6 GHz {flag(w['host_6g'])}")
        print(f"  Guest : 2.4 GHz {flag(w['guest_2g'])}   5 GHz {flag(w['guest_5g'])}   6 GHz {flag(w['guest_6g'])}")
        guest = [w["guest_2g"], w["guest_5g"], w["guest_6g"]]
        if any(v is True for v in guest):
            print("  [ALERT] Guest Wi-Fi is ON (policy: must be off)")
        elif all(v is None for v in guest):
            print("  [WARN] Guest Wi-Fi state not reported (wlan read failed?)")
        else:
            print("  [OK] Guest Wi-Fi is off")

        c = st["counts"]
        section(f"Clients online ({c['total']}: wired {c['wired']}, wifi {c['wifi']}, guest {c['guest']}, iot {c['iot']})")
        if show_clients:
            rows = sorted(st["devices"], key=lambda d: (d["conn"], d["name"] or ""))
            table(rows, ["name", "ip", "mac", "conn", "down", "up", "private"])
            print("  (down/up are raw Deco values; units unconfirmed)")
        else:
            print("  (hidden; run without --no-clients to list)")


def timing_test(client, repeat: int, interval: float) -> dict:
    """Repeated get_status + get_mesh_nodes polls on one session, as the collector will run."""
    section(f"Timing test: {repeat} polls every {interval:.0f}s")
    durations, failures, recovered = [], 0, 0

    def poll() -> int:
        t0 = time.perf_counter()
        client.get_status()
        client.get_mesh_nodes()
        return round((time.perf_counter() - t0) * 1000)

    for i in range(1, repeat + 1):
        start = time.perf_counter()
        try:
            ms = poll()
            durations.append(ms)
            print(f"  poll {i:>3}: {ms} ms")
        except Exception as exc:
            # Collector behaviour: one retry after 5 s before counting a failure.
            print(f"  poll {i:>3}: dropped ({type(exc).__name__}); retrying in 5s")
            time.sleep(5)
            try:
                ms = poll()
                durations.append(ms)
                recovered += 1
                print(f"  poll {i:>3}: recovered on retry, {ms} ms")
            except Exception as exc2:
                failures += 1
                print(f"  poll {i:>3}: FAILED {type(exc2).__name__}: {exc2}")
        if i < repeat:
            time.sleep(max(0.0, interval - (time.perf_counter() - start)))
    summary = {"polls": repeat, "failures": failures, "recovered": recovered}
    if durations:
        summary.update(min_ms=min(durations), median_ms=round(statistics.median(durations)), max_ms=max(durations))
        print(f"  -> min {summary['min_ms']} / median {summary['median_ms']} / max {summary['max_ms']} ms, "
              f"{recovered} recovered on retry, {failures} failed")
    return summary


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Read-only Deco probe for networkMonitor (M2 spike).")
    p.add_argument("--host", help="Main Deco address, e.g. 192.168.68.1 (default: DECO_HOST)")
    p.add_argument("--timeout", type=int, default=60, help="Per-request timeout in seconds (default 60)")
    p.add_argument("--save", action="store_true", help="Write raw results JSON to tools/output/")
    p.add_argument("--no-clients", action="store_true", help="Do not print the client table")
    p.add_argument("--raw", action="store_true",
                   help="Also capture unparsed endpoint responses (implies --save; credentials redacted)")
    p.add_argument("--repeat", type=int, default=0, help="After the probe, run N timed polls")
    p.add_argument("--interval", type=float, default=30, help="Seconds between timed polls (default 30)")
    args = p.parse_args(argv)
    args.save = args.save or args.raw

    host, password = resolve_config(args)
    results = {"host": host, "started": datetime.now().isoformat(timespec="seconds"),
               "timings_ms": {}, "errors": {}}

    print(f"Probing {host} (read-only)")
    section("Reachability")
    err = check_reachable(host, timeout=10)
    if err:
        return _fail(f"Cannot reach {host}: {err}\n"
                     "Check DECO_HOST (the main Deco's IP, usually the default gateway).", EXIT_UNREACHABLE)
    print("  [OK] HTTP reachable")

    client = make_client(host, password, args.timeout)
    timed(results, "supports", client.supports)
    if "supports" in results["errors"]:
        print(f"  [WARN] supports() probe failed: {results['errors']['supports']}")

    section("Login")
    code = login(client, results)
    if code != EXIT_OK:
        _save(results, args.save)
        return code
    print(f"  [OK] logged in ({results['timings_ms']['authorize']} ms)")

    try:
        full_probe(client, results)
        print_report(results, show_clients=not args.no_clients)
        if args.raw:
            raw_probe(client, results)
        if args.repeat > 0:
            results["timing_test"] = timing_test(client, args.repeat, args.interval)
    finally:
        try:
            client.logout()
            print("\n[OK] logged out")
        except Exception as exc:
            print(f"\n[WARN] logout failed: {type(exc).__name__}: {exc}")

    _save(results, args.save)
    data_errors = {k: v for k, v in results["errors"].items() if k != "supports"}
    poll_failures = (results.get("timing_test") or {}).get("failures", 0)
    if data_errors or poll_failures:
        print(f"\nFinished with {len(data_errors)} failed probe call(s) and {poll_failures} failed timing poll(s).")
        return EXIT_PARTIAL
    print("\nAll calls succeeded.")
    return EXIT_OK


def _save(results: dict, enabled: bool):
    if not enabled:
        return
    OUTPUT_DIR.mkdir(exist_ok=True)
    path = OUTPUT_DIR / f"deco_probe_{datetime.now():%Y%m%d_%H%M%S}.json"
    path.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(f"Saved {path}  (contains device names/MACs; git-ignored)")


if __name__ == "__main__":
    sys.exit(main())
