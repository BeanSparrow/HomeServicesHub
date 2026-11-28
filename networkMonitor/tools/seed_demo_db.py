"""Create a demo network.db full of synthetic data for UI development (no Deco needed).

  python tools/seed_demo_db.py <data-dir>        # writes <data-dir>/network.db (overwrites!)

Then run the web app against it:
  set HSH_DATA_DIR=<data-dir>  &  set HSH_DEV_KIT_DIR=..\\homeHub\\hub\\kit  &  python wsgi.py
All names, MACs and numbers are made up.
"""
from __future__ import annotations

import math
import random
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from collector.db import migrate  # noqa: E402

random.seed(42)
NOW = datetime.now().replace(microsecond=0)
iso = lambda dt: dt.isoformat(timespec="seconds")

DEVICES = [  # name, hostname, type, band, private, known, online, owner
    ("Living Room TV", "network device", "tv", "5g", 0, 1, 1, None),
    ("Kitchen Speaker", "network device", "speaker", "2g", 0, 1, 1, None),
    ("Jo's Phone", "OnePlus-Nord", "phone", "5g", 1, 1, 1, "Jo"),
    ("Sam's Phone", "iPhone", "phone", "5g", 1, 1, 1, "Sam"),
    ("Sam's Laptop", "Sams-Laptop", "laptop", "5g", 0, 1, 1, "Sam"),
    ("Office Desktop", "DESKTOP-DEMO01", "pc", "5g", 0, 1, 1, "Jo"),
    ("Robot Vacuum", "Roomba-Demo", "appliance", "2g", 0, 1, 1, None),
    ("Thermostat", "wlan0", "smart home", "2g", 0, 1, 1, None),
    ("Smart Plug 1", "wlan0", "smart home", "2g", 0, 1, 1, None),
    ("Smart Plug 2", "wlan0", "smart home", "2g", 0, 1, 0, None),
    ("Doorbell", "network device", "camera", "2g", 0, 1, 1, None),
    ("Watch", "Watch", "watch", "2g", 1, 1, 1, "Sam"),
    ("Tablet", "Galaxy-Tab", "tablet", "5g", 0, 1, 1, None),
    ("Printer", "HP-Demo", "printer", "5g", 0, 1, 0, None),
    ("Game Console", "network device", "console", "5g", 0, 1, 0, None),
    ("Streaming Stick", "network device", "streaming", "5g", 0, 1, 1, None),
    (None, "network device", "other", "5g", 0, 0, 1, None),
    (None, "Galaxy-S24", "phone", "5g", 1, 0, 1, None),
    (None, "wlan0", "other", "2g", 0, 0, 1, None),
]
VENDORS = ["Samsung Electronics", "Amazon Technologies", "Google LLC", "Espressif Inc.", "Hewlett Packard", None]


def mac(i: int, private: int) -> str:
    first = 0xDA if private else 0x3C
    return f"{first:02x}:5a:b4:{i:02x}:{(i * 7) % 256:02x}:{(i * 13) % 256:02x}"


def main(data_dir: str):
    path = Path(data_dir) / "network.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    migrate(path)
    c = sqlite3.connect(path)

    # devices + events + usage
    for i, (name, host, dtype, band, private, known, online, owner) in enumerate(DEVICES, start=1):
        m = mac(i, private)
        first = NOW - timedelta(days=random.randint(2, 40), hours=random.randint(0, 23))
        last = NOW if online else NOW - timedelta(hours=random.randint(1, 30))
        c.execute("INSERT INTO devices (mac, name, owner, type, known, vendor, private_mac, hostname, client_type, last_ip,"
                  " band, network, online, down_rate, up_rate, last_source, first_seen, last_seen)"
                  " VALUES (?,?,?,?,?,?,?,?,?,?,?,'main',?,?,?,'deco',?,?)",
                  (m, name, owner, dtype, known, None if private else random.choice(VENDORS), private, host,
                   "phone" if dtype == "phone" else "pc" if dtype in ("pc", "laptop") else "other",
                   f"192.168.1.{20 + i * 7}", band, online,
                   random.choice([0, 0, 1, 3, 250, 4200]) if online else None,
                   random.choice([0, 1, 2, 30, 900]) if online else None, iso(first), iso(last)))
        c.execute("INSERT INTO device_events (ts, mac, event, detail) VALUES (?,?, 'new', 'deco')", (iso(first), m))
        c.execute("INSERT INTO device_events (ts, mac, event, detail) VALUES (?,?, 'online', 'deco')", (iso(first), m))
        for k in range(random.randint(0, 4)):
            t = NOW - timedelta(hours=random.randint(2, 48))
            c.execute("INSERT INTO device_events (ts, mac, event) VALUES (?,?, 'offline')", (iso(t), m))
            c.execute("INSERT INTO device_events (ts, mac, event) VALUES (?,?, 'online')", (iso(t + timedelta(minutes=20)), m))
        if not online:
            c.execute("INSERT INTO device_events (ts, mac, event) VALUES (?,?, 'offline')", (iso(last), m))
        for h in range(24):
            hour = (NOW - timedelta(hours=h)).strftime("%Y-%m-%dT%H")
            base = 3000 if dtype in ("tv", "streaming") and 18 <= (NOW - timedelta(hours=h)).hour <= 23 else 40
            down = int(random.expovariate(1 / base)) if online or h > 2 else 0
            c.execute("INSERT INTO usage_hourly VALUES (?,?,120,?,?,?,?)", (m, hour, down * 120, down * 12, down * 3, down))

    # nodes
    nodes = [("aa:bb:cc:00:00:01", "Living Room", "master", None, None, None),
             ("aa:bb:cc:00:00:02", "Office", "slave", "aa:bb:cc:00:00:01", 3, 3),
             ("aa:bb:cc:00:00:03", "Garage", "slave", "aa:bb:cc:00:00:01", 3, 2)]
    for n_mac, name, role, parent, l2, l5 in nodes:
        c.execute("INSERT INTO nodes VALUES (?,?, 'X55', ?, ?, '1.2.10 Build 20241105 Rel. 40010', '1.30', ?, ?, 'connected',"
                  " 'online', ?, ?, 1, ?, ?)",
                  (n_mac, name, role, f"192.168.1.{2 if role == 'master' else random.randint(3, 9)}", parent,
                   None if role == "master" else "2g,5g", l2, l5, iso(NOW - timedelta(days=40)), iso(NOW)))

    c.execute("INSERT INTO wifi_state (ts, host_2g, host_5g, guest_2g, guest_5g, iot) VALUES (?,1,1,0,0,0)",
              (iso(NOW - timedelta(days=3)),))

    # internet checks: 7 days at 30 s, diurnal latency, one outage yesterday
    outage_start = (NOW - timedelta(days=1)).replace(hour=14, minute=12, second=0)
    outage_end = outage_start + timedelta(minutes=6, seconds=30)
    rows, t = [], NOW - timedelta(days=7)
    while t <= NOW:
        down = outage_start <= t < outage_end
        diurnal = 3 * math.sin((t.hour + t.minute / 60) / 24 * 2 * math.pi - 2)
        ms = None if down else round(11 + diurnal + random.expovariate(1 / 1.5) + (25 if random.random() < .004 else 0), 1)
        rows.append((iso(t), 1.0 + random.random() * 2, 0.0, ms, 1.0 if down else 0.0, None if down else round(8 + random.random() * 20, 1), int(not down)))
        t += timedelta(seconds=30)
    c.executemany("INSERT INTO internet_checks VALUES (?,?,?,?,?,?,?)", rows)
    c.execute("INSERT INTO outages (start, end, duration_s, cause) VALUES (?,?,?, 'upstream')",
              (iso(outage_start), iso(outage_end), int((outage_end - outage_start).total_seconds())))

    # speed tests
    for k in range(8):
        ts = NOW - timedelta(days=7 - k, hours=random.randint(0, 10))
        c.execute("INSERT INTO speedtests (ts, requested_by, status, down_mbps, up_mbps, ping_ms, jitter_ms, server, isp)"
                  " VALUES (?, 'Household', 'ok', ?, ?, ?, ?, 'Demo Server, Example City, ST', 'Example ISP')",
                  (iso(ts), round(random.uniform(820, 940), 1), round(random.uniform(800, 900), 1),
                   round(random.uniform(4, 9), 1), round(random.uniform(.5, 2), 1)))

    # Deco load
    t = NOW - timedelta(hours=24)
    while t <= NOW:
        c.execute("INSERT INTO deco_health VALUES (?,?,?)", (iso(t), round(.08 + random.random() * .1, 3), round(.22 + random.random() * .03, 3)))
        t += timedelta(minutes=5)

    # collector heartbeat (fresh, so the UI shows "running")
    for job, ms in [("deco_clients", 2100), ("deco_nodes", 2300), ("deco_wlan", 420), ("deco_perf", 3300),
                    ("internet", 1500), ("lan_scan_ping", 4100)]:
        c.execute("INSERT INTO collector_status VALUES (?,?,?,NULL,?,0,?,?)",
                  (job, iso(NOW - timedelta(seconds=10)), iso(NOW - timedelta(seconds=10)), ms, 2000, 3))
    for key, val in [("collector.started", iso(NOW - timedelta(days=2))), ("deco.poll_seconds", "30"), ("lan_scan.mode", "ping")]:
        c.execute("INSERT INTO kv VALUES (?,?,?)", (key, val, iso(NOW)))
    c.commit()
    c.close()
    print(f"Demo database written: {path}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
