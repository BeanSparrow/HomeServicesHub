"""Collector unit tests (stdlib unittest; no network, no Deco).

Run from networkMonitor/:  python -m unittest discover -s tests -v
"""
import json
import sqlite3
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import requests

from collector import commands as cmd
from collector import netcheck, parsers, rollup, store
from collector.db import migrate
from collector.deco import DecoSession, DecoUnavailable
from collector.jobs import AdaptiveInterval, heartbeat

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "deco_x55_sample.json").read_text())
T0 = datetime(2026, 11, 28, 12, 0, 0)


_OPEN = []


def fresh_db():
    tmp = tempfile.mkdtemp()
    path = Path(tmp) / "test.db"
    migrate(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    _OPEN.append(conn)
    return conn


def tearDownModule():
    for conn in _OPEN:
        conn.close()


class ParserTests(unittest.TestCase):
    def test_clients(self):
        clients = parsers.parse_clients(FIXTURE["client_list"])
        self.assertEqual(len(clients), 3)  # offline entry dropped
        phone = next(c for c in clients if c["client_type"] == "phone")
        self.assertEqual(phone["mac"], "da:11:22:33:44:55")
        self.assertEqual(phone["hostname"], "iPhone")
        self.assertEqual(phone["band"], "5g")
        self.assertEqual(phone["network"], "main")
        self.assertEqual((phone["down"], phone["up"]), (5848, 21456))
        self.assertEqual(clients[0]["hostname"], "Tuya Smart Inc.")
        self.assertEqual(clients[0]["band"], "2g")

    def test_nodes(self):
        nodes = {n["name"]: n for n in parsers.parse_nodes(FIXTURE["device_list"])}
        self.assertEqual(set(nodes), {"Living Room", "Office", "Garage"})
        master = nodes["Living Room"]
        self.assertIsNone(master["level_2g"])  # master's 0/0 is not a reading
        self.assertIsNone(master["parent_mac"])
        base = nodes["Garage"]
        self.assertEqual((base["level_2g"], base["level_5g"]), (3, 2))
        self.assertEqual(base["parent_mac"], "aa:bb:cc:00:00:01")
        self.assertEqual(base["backhaul_bands"], "2g,5g")

    def test_wlan_and_guest_state(self):
        w = parsers.parse_wlan(FIXTURE["wlan"])
        self.assertEqual(w, {"host_2g": 1, "host_5g": 1, "guest_2g": 0, "guest_5g": 0, "iot": 0})
        self.assertEqual(parsers.guest_state(w), "off")
        self.assertEqual(parsers.guest_state({**w, "guest_5g": 1}), "on")
        self.assertEqual(parsers.guest_state(parsers.parse_wlan({})), "unknown")
        self.assertEqual(parsers.guest_state({**w, "guest_2g": None}), "unknown")

    def test_performance(self):
        self.assertEqual(parsers.parse_performance(FIXTURE["performance"]), {"cpu": 0.09, "mem": 0.23})

    def test_mac_helpers(self):
        self.assertEqual(parsers.norm_mac("3C-5A-B4-00-00-2D"), "3c:5a:b4:00:00:2d")
        self.assertIsNone(parsers.norm_mac("nope"))
        self.assertTrue(parsers.is_private_mac("da:11:22:33:44:55"))
        self.assertFalse(parsers.is_private_mac("3c:5a:b4:00:00:2d"))
        self.assertEqual(parsers.decode_name("wlan0"), "wlan0")  # not base64 -> raw

    def test_scan_output(self):
        arp = "192.168.1.10\t3c:5a:b4:00:00:10\tVendor\n192.168.1.11\t3c:5a:b4:00:00:11\tiRobot\njunk line\n"
        self.assertEqual(parsers.parse_arp_scan(arp), [
            {"ip": "192.168.1.10", "mac": "3c:5a:b4:00:00:10"},
            {"ip": "192.168.1.11", "mac": "3c:5a:b4:00:00:11"}])
        self.assertEqual(parsers.parse_fping("192.168.1.1\n192.168.1.20\n\n"), ["192.168.1.1", "192.168.1.20"])

    def test_speedtest(self):
        out = json.dumps({"type": "result", "ping": {"latency": 9.8, "jitter": 1.2},
                          "download": {"bandwidth": 117_500_000}, "upload": {"bandwidth": 112_000_000},
                          "isp": "Example ISP", "server": {"name": "Example", "location": "Example City, ST"},
                          "result": {"url": "https://www.speedtest.net/result/c/x"}})
        r = parsers.parse_speedtest(out)
        self.assertEqual((r["down_mbps"], r["up_mbps"]), (940.0, 896.0))
        self.assertEqual(r["server"], "Example, Example City, ST")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.conn = fresh_db()
        self.clients = parsers.parse_clients(FIXTURE["client_list"])

    def events(self, mac=None):
        sql, args = "SELECT mac, event FROM device_events", ()
        if mac:
            sql, args = sql + " WHERE mac = ?", (mac,)
        return [(r["mac"], r["event"]) for r in self.conn.execute(sql + " ORDER BY id", args)]

    def test_new_devices_then_ip_change(self):
        counts = store.observe_devices(self.conn, self.clients, "deco", T0)
        self.assertEqual(counts["new"], 3)
        row = self.conn.execute("SELECT * FROM devices WHERE mac = 'da:11:22:33:44:55'").fetchone()
        self.assertEqual((row["known"], row["private_mac"], row["type"], row["online"]), (0, 1, "phone", 1))

        moved = [dict(c, ip="192.168.1.199") if c["client_type"] == "phone" else c for c in self.clients]
        counts = store.observe_devices(self.conn, moved, "deco", T0 + timedelta(seconds=30))
        self.assertEqual((counts["new"], counts["ip_changes"]), (0, 1))
        self.assertIn(("da:11:22:33:44:55", "ip_change"), self.events())

    def test_arp_does_not_overwrite_deco_fields(self):
        store.observe_devices(self.conn, self.clients, "deco", T0)
        store.observe_devices(self.conn, [{"mac": "da:11:22:33:44:55", "ip": "192.168.1.167"}], "arp", T0)
        row = self.conn.execute("SELECT hostname, band FROM devices WHERE mac = 'da:11:22:33:44:55'").fetchone()
        self.assertEqual((row["hostname"], row["band"]), ("iPhone", "5g"))

    def test_offline_sweep_and_guard(self):
        store.observe_devices(self.conn, self.clients, "deco", T0)
        later = T0 + timedelta(seconds=200)
        # No source succeeded recently: we're blind, so nothing goes offline.
        self.assertEqual(store.sweep_offline(self.conn, later, 90, last_source_ok=T0), 0)
        # A source just succeeded but these devices weren't in it: offline.
        self.assertEqual(store.sweep_offline(self.conn, later, 90, last_source_ok=later), 3)
        self.assertIn(("da:11:22:33:44:55", "offline"), self.events())
        # Coming back records an online event.
        counts = store.observe_devices(self.conn, self.clients[:1], "deco", later + timedelta(seconds=30))
        self.assertEqual(counts["came_online"], 1)

    def test_refresh_by_ip(self):
        store.observe_devices(self.conn, self.clients, "deco", T0)
        self.assertEqual(store.refresh_by_ip(self.conn, ["192.168.1.151", "192.168.1.250"], T0), 1)

    def test_usage_hourly(self):
        store.record_usage(self.conn, self.clients, T0)
        store.record_usage(self.conn, self.clients, T0 + timedelta(seconds=30))
        row = self.conn.execute("SELECT * FROM usage_hourly WHERE mac = 'da:11:22:33:44:55'").fetchone()
        self.assertEqual((row["samples"], row["sum_down"], row["max_up"]), (2, 11696, 21456))

    def test_nodes_events_and_missing(self):
        nodes = parsers.parse_nodes(FIXTURE["device_list"])
        store.observe_nodes(self.conn, nodes, T0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0], 3)
        changed = [dict(n, inet_status="offline") if n["name"] == "Garage" else n for n in nodes]
        counts = store.observe_nodes(self.conn, changed, T0 + timedelta(seconds=30))
        self.assertEqual(counts["changes"], 1)
        counts = store.observe_nodes(self.conn, nodes[:2], T0 + timedelta(seconds=60))
        offline = self.conn.execute("SELECT name FROM nodes WHERE online = 0").fetchall()
        self.assertEqual([r["name"] for r in offline], ["Garage"])

    def test_wifi_written_on_change_only(self):
        w = parsers.parse_wlan(FIXTURE["wlan"])
        self.assertTrue(store.observe_wifi(self.conn, w, T0))
        self.assertFalse(store.observe_wifi(self.conn, w, T0 + timedelta(seconds=60)))
        self.assertTrue(store.observe_wifi(self.conn, {**w, "guest_5g": 1}, T0 + timedelta(seconds=120)))


class InternetTests(unittest.TestCase):
    def test_check_result(self):
        P = netcheck.PingResult
        pings = {"192.168.1.1": P(True, 1.2, 0.0), "1.1.1.1": P(True, 10.0, 0.0), "8.8.8.8": P(False, None, 1.0)}
        r = netcheck.run_internet_check("192.168.1.1", ["1.1.1.1", "8.8.8.8"], "x", False,
                                        pinger=lambda h, _p: pings[h], dns=lambda h: 15.0)
        self.assertEqual((r["up"], r["ext_ms"], r["ext_loss"], r["gw_alive"]), (1, 10.0, 0.5, True))

    def test_outage_lifecycle(self):
        conn = fresh_db()
        tr = netcheck.OutageTracker()
        down = {"up": 0, "gw_alive": True}
        self.assertIsNone(tr.update(conn, down, T0))                       # 1st down: not yet
        self.assertEqual(tr.update(conn, down, T0 + timedelta(seconds=30)), "opened")
        row = conn.execute("SELECT * FROM outages").fetchone()
        self.assertEqual((row["start"], row["cause"]), (T0.isoformat(), "upstream"))
        self.assertEqual(tr.update(conn, {"up": 1}, T0 + timedelta(seconds=90)), "closed")
        self.assertEqual(conn.execute("SELECT duration_s FROM outages").fetchone()[0], 90)


class DecoSessionTests(unittest.TestCase):
    def make(self, client):
        return DecoSession("http://x", "pw", client_factory=lambda *a: client, sleep=lambda s: None)

    def test_retry_once_on_drop(self):
        calls = []

        class C:
            def authorize(self): calls.append("auth")
            def request(self, path, body):
                calls.append("req")
                if calls.count("req") == 1:
                    raise requests.ConnectionError("Remote end closed connection")
                return {"client_list": []}
        s = self.make(C())
        self.assertEqual(s.read("clients"), {"client_list": []})
        self.assertEqual(calls, ["auth", "req", "req"])

    def test_login_backoff_and_classification(self):
        class C:
            def authorize(self): raise requests.ConnectionError("dropped")
        s = self.make(C())
        with self.assertRaises(DecoUnavailable) as ctx:
            s.read("clients")
        self.assertEqual(ctx.exception.kind, "dropped")
        with self.assertRaises(DecoUnavailable) as ctx:
            s.read("clients")  # inside the 10 s backoff window: no new login attempt
        self.assertEqual(ctx.exception.kind, "backoff")

    def test_rejected_login(self):
        class C:
            def authorize(self): raise Exception("TplinkRouter - Cannot authorize! Error - 'stok'")
        with self.assertRaises(DecoUnavailable) as ctx:
            self.make(C()).read("nodes")
        self.assertEqual(ctx.exception.kind, "rejected")


class JobPlumbingTests(unittest.TestCase):
    def test_heartbeat(self):
        conn = fresh_db()
        heartbeat(conn, "x", True, None, 10, T0)
        heartbeat(conn, "x", False, "boom", 20, T0 + timedelta(seconds=30))
        heartbeat(conn, "x", False, "boom", 20, T0 + timedelta(seconds=60))
        r = conn.execute("SELECT * FROM collector_status WHERE job = 'x'").fetchone()
        self.assertEqual((r["runs"], r["failures"], r["consecutive_failures"], r["last_ok"]),
                         (3, 2, 2, T0.isoformat()))
        heartbeat(conn, "x", True, None, 5, T0 + timedelta(seconds=90))
        self.assertEqual(conn.execute("SELECT consecutive_failures FROM collector_status").fetchone()[0], 0)

    def test_adaptive_interval(self):
        a = AdaptiveInterval(30)
        t = 0.0
        for i in range(20):
            res = a.record(ok=(i % 3 != 0), now=t)  # ~35 % failures
            t += 30
        self.assertEqual(res, 60)
        for _ in range(130):  # an hour+ of clean polls at 60 s
            res = a.record(ok=True, now=t) or res
            t += 60
        self.assertEqual(a.current, 30)

    def test_commands_queue(self):
        conn = fresh_db()
        conn.execute("INSERT INTO commands (ts, type, requested_by) VALUES (?, 'speedtest', 'Household')", (T0.isoformat(),))
        job = cmd.claim_next(conn)
        self.assertEqual(job["type"], "speedtest")
        self.assertIsNone(cmd.claim_next(conn))
        self.assertEqual(cmd.recover_stuck(conn), 1)
        with self.assertRaises(cmd.CommandError):
            cmd.run_speedtest(accept_license=False)


class RollupTests(unittest.TestCase):
    def test_internet_and_purge(self):
        conn = fresh_db()
        day = datetime(2026, 11, 27)
        for i in range(10):
            conn.execute("INSERT INTO internet_checks (ts, ext_ms, up) VALUES (?, ?, ?)",
                         ((day + timedelta(minutes=i)).isoformat(), 10.0 + i, int(i != 5)))
        conn.execute("INSERT INTO outages (start, end, duration_s, cause) VALUES (?, ?, 60, 'upstream')",
                     ((day + timedelta(hours=1)).isoformat(), (day + timedelta(hours=1, minutes=1)).isoformat()))
        conn.execute("INSERT INTO internet_checks (ts, up) VALUES ('2026-01-01T00:00:00', 1)")  # past retention
        out = rollup.run_rollup(conn, retention_days=90, today=date(2026, 11, 28))
        r = conn.execute("SELECT * FROM internet_daily WHERE day = '2026-11-27'").fetchone()
        self.assertEqual((r["checks"], r["uptime_pct"], r["outages"], r["outage_minutes"]), (10, 90.0, 1, 1.0))
        self.assertEqual(out["purged"]["internet_checks"], 1)

    def test_device_online_minutes(self):
        conn = fresh_db()
        conn.execute("INSERT INTO devices (mac, first_seen, last_seen) VALUES ('m', '2026-11-26T08:00:00', 'x')")
        for ts, ev in [("2026-11-26T23:00:00", "online"), ("2026-11-27T02:00:00", "offline"),
                       ("2026-11-27T20:00:00", "online")]:
            conn.execute("INSERT INTO device_events (ts, mac, event) VALUES (?, 'm', ?)", (ts, ev))
        rollup.run_rollup(conn, 90, today=date(2026, 11, 28))
        minutes = conn.execute("SELECT online_minutes FROM device_daily WHERE day = '2026-11-27'").fetchone()[0]
        self.assertEqual(minutes, 120 + 240)  # 00:00-02:00 and 20:00-24:00


if __name__ == "__main__":
    unittest.main()
