"""MCP tool endpoint tests (per-file tools in web/tools/), against the synthetic demo database."""
import importlib.util
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXPECTED = {
    "list_devices": "read", "get_device": "read", "internet_status": "read", "mesh_status": "read",
    "speedtest_history": "read", "system_status": "read",
    "update_device": "write", "mark_all_known": "write", "run_speedtest": "write",
    "reboot_mesh": "protected", "forget_device": "protected",
}


def seed(path):
    spec = importlib.util.spec_from_file_location("seed_demo_db", ROOT / "tools" / "seed_demo_db.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(path)


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        seed(cls.tmp)
        os.environ.update(HSH_DATA_DIR=cls.tmp, HUB_URL="http://127.0.0.1:9", SPEEDTEST_ACCEPT_LICENSE="false")
        from web import create_app
        cls.app = create_app()
        cls.app.testing = True

    def setUp(self):
        self.c = self.app.test_client()
        self.db = sqlite3.connect(Path(self.tmp) / "network.db")
        self.db.row_factory = sqlite3.Row

    def tearDown(self):
        self.db.close()

    def call(self, name, args=None, **context):
        return self.c.post(f"/api/tools/{name}", json={"args": args or {}, "context": {"client": "test", **context}})

    def test_discovery(self):
        tools = {t["name"]: t for t in self.c.get("/api/tools").json}
        self.assertEqual({k: v["tier"] for k, v in tools.items()}, EXPECTED)
        for t in tools.values():
            self.assertTrue(t["description"])
            self.assertEqual(t["input_schema"]["type"], "object")

    def test_blocked_through_proxy(self):
        self.assertEqual(self.c.get("/api/tools", headers={"X-Forwarded-For": "192.168.1.50"}).status_code, 404)
        r = self.c.post("/api/tools/list_devices", json={}, headers={"X-Forwarded-For": "192.168.1.50"})
        self.assertEqual(r.status_code, 404)

    def test_read_tools(self):
        r = self.call("list_devices", {"status": "online", "limit": 5})
        self.assertEqual(r.status_code, 200)
        self.assertLessEqual(len(r.json["result"]["devices"]), 5)
        self.assertTrue(all(d["online"] for d in r.json["result"]["devices"]))
        for name in ("internet_status", "mesh_status", "speedtest_history", "system_status"):
            self.assertEqual(self.call(name).status_code, 200, name)
        mesh = self.call("mesh_status").json["result"]
        self.assertEqual(len(mesh["nodes"]), 3)
        self.assertEqual(mesh["wifi"]["guest_check"], "off")
        dev = self.call("get_device", {"search": "Thermostat"}).json["result"]
        self.assertEqual(dev["name"], "Thermostat")

    def test_validation(self):
        self.assertIn("must be one of", self.call("list_devices", {"status": "bogus"}).json["error"])
        self.assertIn("unknown argument", self.call("list_devices", {"nope": 1}).json["error"])
        self.assertIn("must be integer", self.call("list_devices", {"limit": "5"}).json["error"])
        self.assertEqual(self.call("does_not_exist").status_code, 404)
        r = self.call("get_device", {"search": "Phone"})  # several phones -> ambiguous
        self.assertEqual(r.status_code, 400)
        self.assertIn("matches", r.json["error"])

    def test_write_tool(self):
        mac = self.db.execute("SELECT mac FROM devices WHERE name = 'Printer'").fetchone()[0]
        r = self.call("update_device", {"mac": mac, "notes": "Upstairs office", "known": True})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(self.db.execute("SELECT notes FROM devices WHERE mac = ?", (mac,)).fetchone()[0], "Upstairs office")
        self.assertEqual(self.call("run_speedtest").status_code, 409)  # licence not accepted in tests

    def test_protected_needs_approval(self):
        self.assertEqual(self.call("reboot_mesh").status_code, 403)
        r = self.call("reboot_mesh", {"reason": "test"}, approved_by="Tester")
        self.assertEqual(r.status_code, 200, r.json)
        self.assertEqual(self.db.execute("SELECT requested_by FROM commands WHERE type = 'reboot'").fetchone()[0], "Tester")
        self.assertEqual(self.call("reboot_mesh", approved_by="Tester").status_code, 409)  # already queued
        self.db.execute("DELETE FROM commands")
        self.db.commit()


if __name__ == "__main__":
    unittest.main()
