"""mcpGateway tests: pairing, auth, MCP JSON-RPC, grants, forwarding, approvals, built-ins.

The hub and modules are mocked; no network needed.  Run from mcpGateway/:
    python -m unittest discover -s tests -v
"""
import json
import os
import tempfile
import unittest

TOOLS = {
    "network__list_devices": {"full_name": "network__list_devices", "module": "network", "module_name": "Network",
                              "name": "list_devices", "tier": "read", "description": "List devices",
                              "input_schema": {"type": "object", "properties": {}}, "url": "http://network:5000"},
    "network__update_device": {"full_name": "network__update_device", "module": "network", "module_name": "Network",
                               "name": "update_device", "tier": "write", "description": "Update a device",
                               "input_schema": {"type": "object", "properties": {"mac": {"type": "string"}}}, "url": "http://network:5000"},
    "network__reboot_mesh": {"full_name": "network__reboot_mesh", "module": "network", "module_name": "Network",
                             "name": "reboot_mesh", "tier": "protected", "description": "Reboot",
                             "input_schema": {"type": "object", "properties": {}}, "url": "http://network:5000"},
}


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.update(HSH_DATA_DIR=tempfile.mkdtemp(), HUB_URL="http://hub.invalid", HSH_PUBLIC_URL="",
                          HSH_UPSTREAM_BACKGROUND="0")
        from app import create_app, hub, views
        cls.app = create_app()
        cls.app.testing = True
        cls.hub, cls.views = hub, views
        up = cls.app.extensions["upstream"]
        cls.calls = []
        up.refresh = lambda force=False: {"modules": [{"id": "network", "name": "Network", "status": "ok", "tools": 3, "error": None}],
                                          "tools": TOOLS, "errors": {}}
        up.peek = lambda: {"modules": [], "tools": TOOLS, "errors": {}}
        up.catalog = lambda: TOOLS
        up.modules = lambda: [{"id": "network", "name": "Network", "status": "ok", "tools": 3, "error": None}]

        def fake_call(tool, args, context, timeout):
            cls.calls.append((tool["full_name"], args, context))
            return {"ok": True, "tool": tool["name"]}, None
        up.call = fake_call
        # Hub: PIN 2468 belongs to "Tester"; audit is a no-op.
        hub.verify_pin = lambda pin: ({"id": 1, "name": "Tester", "color": "#000"}, None) if pin == "2468" else (None, ("Incorrect PIN", 401))
        hub.audit = lambda *a, **k: None
        hub.member_names = lambda: ["Tester"]

    def setUp(self):
        self.c = self.app.test_client()
        self.calls.clear()

    # ----- helpers -----

    def pair(self, level="read", name="Test PC"):
        r = self.c.post("/api/clients/pair", json={"pin": "2468", "name": name, "default_level": level})
        self.assertEqual(r.status_code, 200, r.json)
        r2 = self.c.post("/api/pair", json={"code": r.json["code"], "device_name": "LAPTOP-1"})
        self.assertEqual(r2.status_code, 200, r2.json)
        return r2.json["key"]

    def rpc(self, key, method, params=None, mid=1):
        msg = {"jsonrpc": "2.0", "method": method}
        if mid is not None:
            msg["id"] = mid
        if params is not None:
            msg["params"] = params
        return self.c.post("/rpc", json=msg, headers={"Authorization": f"Bearer {key}"})

    def tool_text(self, r):
        res = r.json["result"]
        return res, json.loads(res["content"][0]["text"]) if res["content"][0]["text"].startswith(("{", "[")) else res["content"][0]["text"]

    # ----- pairing / auth -----

    def test_pairing_flow(self):
        r = self.c.post("/api/clients/pair", json={"pin": "0000", "name": "x"})
        self.assertEqual(r.status_code, 401)
        r = self.c.post("/api/clients/pair", json={"pin": "2468", "name": "Office"})
        code = r.json["code"]
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertIn("connect.ps1", r.json["commands"]["windows"])
        ok = self.c.post("/api/pair", data={"code": code.lower(), "device_name": "DESK", "format": "env"})
        self.assertEqual(ok.status_code, 200)
        self.assertIn("HSH_KEY=hshk_", ok.get_data(as_text=True))
        again = self.c.post("/api/pair", json={"code": code})
        self.assertEqual(again.status_code, 401)  # single use

    def test_pairing_rate_limit(self):
        for _ in range(5):
            self.c.post("/api/pair", json={"code": "AAAA-AAAA"}, environ_base={"REMOTE_ADDR": "10.9.9.9"})
        r = self.c.post("/api/pair", json={"code": "AAAA-AAAA"}, environ_base={"REMOTE_ADDR": "10.9.9.9"})
        self.assertEqual(r.status_code, 429)

    def test_unregistered_gets_nothing(self):
        self.assertEqual(self.c.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code, 403)
        self.assertEqual(self.rpc("hshk_bogus", "tools/list").status_code, 403)

    def test_origin_check(self):
        key = self.pair()
        r = self.c.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                        headers={"Authorization": f"Bearer {key}", "Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)

    # ----- protocol -----

    def test_initialize_and_notifications(self):
        key = self.pair()
        r = self.rpc(key, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        self.assertEqual(r.json["result"]["protocolVersion"], "2025-03-26")
        self.assertIn("tools", r.json["result"]["capabilities"])
        self.assertTrue(r.headers.get("Mcp-Session-Id"))
        self.assertEqual(self.rpc(key, "notifications/initialized", mid=None).status_code, 202)
        self.assertEqual(self.rpc(key, "ping").json["result"], {})
        self.assertEqual(self.rpc(key, "bogus/method").json["error"]["code"], -32601)
        self.assertEqual(self.c.get("/rpc").status_code, 405)

    def test_tools_list_respects_grants(self):
        names = lambda k: {t["name"] for t in self.rpc(k, "tools/list").json["result"]["tools"]}
        read_key = self.pair("read")
        self.assertIn("network__list_devices", names(read_key))
        self.assertNotIn("network__update_device", names(read_key))
        self.assertIn("hub__whoami", names(read_key))
        all_key = self.pair("protected")
        self.assertTrue({"network__update_device", "network__reboot_mesh"} <= names(all_key))
        none_key = self.pair("none")
        self.assertEqual({n for n in names(none_key) if n.startswith("network")}, set())

    # ----- calls -----

    def test_read_and_write_forwarding(self):
        key = self.pair("write")
        res, body = self.tool_text(self.rpc(key, "tools/call", {"name": "network__list_devices", "arguments": {}}))
        self.assertFalse(res["isError"])
        self.assertEqual(body["tool"], "list_devices")
        self.rpc(key, "tools/call", {"name": "network__update_device", "arguments": {"mac": "aa:bb"}})
        self.assertEqual(self.calls[-1][0], "network__update_device")
        self.assertEqual(self.calls[-1][2]["client"], "Test PC (LAPTOP-1)")

    def test_denied_without_grant(self):
        key = self.pair("read")
        res, text = self.tool_text(self.rpc(key, "tools/call", {"name": "network__update_device", "arguments": {}}))
        self.assertTrue(res["isError"])
        self.assertIn("Not permitted", text)
        self.assertEqual(self.calls, [])
        unknown = self.rpc(key, "tools/call", {"name": "network__nope", "arguments": {}})
        self.assertEqual(unknown.json["error"]["code"], -32602)

    def test_protected_approval_flow(self):
        key = self.pair("protected")
        res, body = self.tool_text(self.rpc(key, "tools/call", {"name": "network__reboot_mesh", "arguments": {"reason": "slow"}}))
        self.assertEqual(body["status"], "approval_required")
        aid = body["approval_id"]
        self.assertEqual(self.calls, [])  # nothing ran yet
        self.assertEqual(self.c.get("/api/alerts").json[0]["level"], "warn")
        _, status = self.tool_text(self.rpc(key, "tools/call", {"name": "hub__check_approval", "arguments": {"approval_id": aid}}))
        self.assertEqual(status["status"], "pending")

        self.assertEqual(self.c.post(f"/api/approvals/{aid}/decide", json={"pin": "1111", "decision": "approve"}).status_code, 401)
        r = self.c.post(f"/api/approvals/{aid}/decide", json={"pin": "2468", "decision": "approve"})
        self.assertEqual(r.json["approval"]["status"], "executed")
        self.assertEqual(self.calls[-1][2]["approved_by"], "Tester")
        _, done = self.tool_text(self.rpc(key, "tools/call", {"name": "hub__check_approval", "arguments": {"approval_id": aid}}))
        self.assertEqual(done["status"], "executed")
        self.assertEqual(done["result"]["tool"], "reboot_mesh")
        self.assertEqual(self.c.post(f"/api/approvals/{aid}/decide", json={"pin": "2468", "decision": "deny"}).status_code, 409)

        # Another client can't read this approval.
        other = self.pair("protected", name="Other")
        res, text = self.tool_text(self.rpc(other, "tools/call", {"name": "hub__check_approval", "arguments": {"approval_id": aid}}))
        self.assertTrue(res["isError"])

    def test_builtins(self):
        key = self.pair("write")
        _, who = self.tool_text(self.rpc(key, "tools/call", {"name": "hub__whoami", "arguments": {}}))
        self.assertEqual(who["access"], {"network": "write"})
        _, mods = self.tool_text(self.rpc(key, "tools/call", {"name": "hub__list_modules", "arguments": {}}))
        self.assertEqual(mods["modules"][0]["tools_available"], 2)
        res, text = self.tool_text(self.rpc(key, "tools/call", {"name": "hub__check_approval", "arguments": {}}))
        self.assertTrue(res["isError"])  # missing required arg

    def test_grants_and_revoke(self):
        key = self.pair("read")
        cid = self.app.test_client().get("/clients")  # page renders
        self.assertEqual(cid.status_code, 200)
        import sqlite3
        conn = sqlite3.connect(self.app.config["DB_PATH"])
        client_id = conn.execute("SELECT id FROM clients ORDER BY id DESC LIMIT 1").fetchone()[0]
        conn.close()
        r = self.c.post(f"/api/clients/{client_id}/grants", json={"pin": "2468", "grants": {"network": "write"}, "default_level": "none"})
        self.assertEqual(r.status_code, 200)
        names = {t["name"] for t in self.rpc(key, "tools/list").json["result"]["tools"]}
        self.assertIn("network__update_device", names)
        self.c.post(f"/api/clients/{client_id}/enabled", json={"pin": "2468", "enabled": False})
        self.assertEqual(self.rpc(key, "ping").status_code, 403)

    def test_pages_and_contract(self):
        for url in ("/", "/clients", "/tools", "/activity"):
            self.assertEqual(self.c.get(url).status_code, 200, url)
        self.assertEqual(self.c.get("/api/manifest").json["id"], "mcp")
        self.assertEqual(self.c.get("/api/widget").json["type"], "status")
        ps1 = self.c.get("/connect.ps1").get_data(as_text=True)
        self.assertIn("http://localhost", ps1)
        self.assertNotIn("__HSH_BASE__", ps1)
        sh = self.c.get("/connect.sh", headers={"X-Forwarded-Prefix": "/mcp"}).get_data(as_text=True)
        self.assertIn("BASE='http://localhost/mcp'", sh)
        self.assertNotIn("\r\n", sh)

    def test_hub_polled_endpoints_never_call_the_hub(self):
        # The hub polls health/widget/alerts; if they called back into the hub, the two would loop
        # until timeouts (tile missing from the dashboard, status "degraded").
        up = self.app.extensions["upstream"]
        saved_refresh, saved_catalog, saved_peek = up.refresh, up.catalog, up.peek

        def boom(*a, **k):
            raise AssertionError("hub-polled endpoint tried to refresh from the hub")
        up.refresh = up.catalog = boom
        try:
            r = self.c.get("/api/health")
            self.assertEqual(r.json["status"], "ok")
            self.assertEqual(self.c.get("/api/widget").status_code, 200)
            self.assertEqual(self.c.get("/api/alerts").status_code, 200)
            self.assertEqual(self.c.get("/api/manifest").status_code, 200)
            # A failed background refresh shows as degraded, still without calling out.
            up.peek = lambda: {"modules": [], "tools": {}, "errors": {"hub": "ConnectTimeout"}}
            self.assertEqual(self.c.get("/api/health").json["status"], "degraded")
        finally:
            up.refresh, up.catalog, up.peek = saved_refresh, saved_catalog, saved_peek


if __name__ == "__main__":
    unittest.main()
