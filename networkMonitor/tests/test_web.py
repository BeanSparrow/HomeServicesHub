"""Web UI + module contract tests, run against the synthetic demo database (no hub, no Deco).

Run from networkMonitor/:  python -m unittest discover -s tests -v
"""
import importlib.util
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_seeder():
    spec = importlib.util.spec_from_file_location("seed_demo_db", ROOT / "tools" / "seed_demo_db.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        load_seeder().main(cls.tmp)
        os.environ.update(HSH_DATA_DIR=cls.tmp, HUB_URL="http://127.0.0.1:9", SPEEDTEST_ACCEPT_LICENSE="false")
        from web import create_app, hub
        cls.hub = hub
        cls.app = create_app()
        cls.app.testing = True

    def setUp(self):
        self.client = self.app.test_client()
        self.db = sqlite3.connect(Path(self.tmp) / "network.db")
        self.db.row_factory = sqlite3.Row
        self._orig_verify = self.hub.verify_pin

    def tearDown(self):
        self.hub.verify_pin = self._orig_verify
        self.db.close()

    # ----- contract -----

    def test_contract(self):
        self.assertEqual(self.client.get("/api/manifest").json["id"], "network")
        self.assertEqual(self.client.get("/api/health").json["status"], "ok")
        w = self.client.get("/api/widget").json
        self.assertEqual(w["type"], "status")
        self.assertEqual([i["label"] for i in w["items"]], ["Internet", "Mesh", "Devices online", "Guest Wi-Fi"])
        alerts = self.client.get("/api/alerts").json
        self.assertTrue(any("new device" in a["text"] for a in alerts))
        self.assertTrue(all(not a["link"].startswith("http") for a in alerts))

    def test_guest_on_is_critical(self):
        self.db.execute("INSERT INTO wifi_state (ts, host_2g, host_5g, guest_2g, guest_5g, iot) VALUES (?,1,1,0,1,0)",
                        (datetime.now().isoformat(timespec="seconds"),))
        self.db.commit()
        try:
            alerts = self.client.get("/api/alerts").json
            self.assertIn("crit", [a["level"] for a in alerts if "Guest" in a["text"]])
        finally:
            self.db.execute("DELETE FROM wifi_state WHERE guest_5g = 1")
            self.db.commit()

    def test_stale_collector_degrades_health(self):
        old = (datetime.now() - timedelta(minutes=10)).isoformat(timespec="seconds")
        saved = self.db.execute("SELECT job, last_run, last_ok FROM collector_status").fetchall()
        self.db.execute("UPDATE collector_status SET last_run = ?, last_ok = ?", (old, old))
        self.db.commit()
        try:
            self.assertEqual(self.client.get("/api/health").json["status"], "degraded")
            texts = [a["text"] for a in self.client.get("/api/alerts").json]
            self.assertIn("Guest Wi-Fi state unverified", texts)
            self.assertIn("Network collector is not running", texts)
        finally:
            for r in saved:
                self.db.execute("UPDATE collector_status SET last_run = ?, last_ok = ? WHERE job = ?",
                                (r["last_run"], r["last_ok"], r["job"]))
            self.db.commit()

    # ----- pages -----

    def test_pages_render(self):
        mac = self.db.execute("SELECT mac FROM devices LIMIT 1").fetchone()[0]
        for url in ("/", "/devices", "/devices?filter=new", f"/devices/{mac}", "/internet", "/internet?span=7d", "/system"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertIn(b"hsh-tabs", r.data, url)
        self.assertEqual(self.client.get("/devices/00:00:00:00:00:00").status_code, 404)

    def test_prefix_links(self):
        """Behind Caddy, links must carry the /network prefix."""
        r = self.client.get("/", headers={"X-Forwarded-Prefix": "/network"})
        self.assertIn(b'href="/network/devices"', r.data)

    # ----- actions -----

    def test_device_save(self):
        mac = self.db.execute("SELECT mac FROM devices WHERE known = 0 LIMIT 1").fetchone()[0]
        r = self.client.post(f"/devices/{mac}", data={"name": "Test Name", "type": "tv", "owner": "", "known": "1"})
        self.assertEqual(r.status_code, 302)
        row = self.db.execute("SELECT name, type, known, owner FROM devices WHERE mac = ?", (mac,)).fetchone()
        self.assertEqual(tuple(row), ("Test Name", "tv", 1, None))
        r = self.client.post(f"/devices/{mac}", data={"name": "x", "type": "not-a-type"})
        self.assertEqual(self.db.execute("SELECT type, known FROM devices WHERE mac = ?", (mac,)).fetchone()[:], ("tv", 0))

    def test_speedtest_disabled_without_license(self):
        self.assertEqual(self.client.post("/api/speedtest").status_code, 409)

    def test_reboot_requires_pin(self):
        self.hub.verify_pin = lambda pin: (None, ("Incorrect PIN", 401))
        self.assertEqual(self.client.post("/api/reboot", json={"pin": "0000"}).status_code, 401)
        self.assertIsNone(self.db.execute("SELECT 1 FROM commands WHERE type = 'reboot'").fetchone())

        self.hub.verify_pin = lambda pin: ({"id": 1, "name": "Tester", "color": "#000000"}, None)
        self.hub.audit = lambda *a, **k: None
        r = self.client.post("/api/reboot", json={"pin": "2468"})
        self.assertEqual(r.status_code, 202)
        self.assertEqual(self.client.post("/api/reboot", json={"pin": "2468"}).status_code, 409)  # already queued
        cid = r.json["id"]
        self.assertEqual(self.client.get(f"/api/commands/{cid}").json["status"], "queued")
        self.db.execute("DELETE FROM commands")
        self.db.commit()

    def test_mark_all_known(self):
        r = self.client.post("/api/devices/known-all")
        self.assertTrue(r.json["ok"])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM devices WHERE known = 0").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
