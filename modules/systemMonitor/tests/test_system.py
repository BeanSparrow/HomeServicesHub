"""systemMonitor tests: parsing helpers, scope enforcement, logs API, restart, contract, alerts, AI tools.

Docker is faked at the HTTP layer (Docker._req), so the real client code runs. No Docker or hub needed.
Run from modules/systemMonitor/:  python -m unittest discover -s tests -v
"""
import json
import os
import sqlite3
import struct
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import docker as dk  # noqa: E402
from app import rules  # noqa: E402

NOW_NS = time.time_ns()


def rfc(ns: int) -> str:
    s, frac = divmod(ns, 1_000_000_000)
    return datetime.fromtimestamp(s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + f".{frac:09d}Z"


def frame(stream: int, text: str) -> bytes:
    payload = text.encode()
    return bytes([stream, 0, 0, 0]) + struct.pack(">I", len(payload)) + payload


def container(name, project, service, state="running", status="Up 5 minutes (healthy)", module=None):
    return {"Id": name + "-id", "Names": ["/" + name], "Image": f"{project}:latest", "State": state, "Status": status,
            "Created": 1, "Labels": {dk.PROJECT_LABEL: project, dk.SERVICE_LABEL: service, **({dk.MODULE_LABEL: module} if module else {})}}


CONTAINERS = [
    container("hsh-network-network-1", "hsh-network", "network"),
    container("hsh-network-network-collector-1", "hsh-network", "network-collector", status="Up 5 minutes"),
    container("hsh-hub-proxy-1", "hsh-hub", "proxy", status="Up 1 hour"),
    container("unrelated-db-1", "unrelated", "db"),
]
LOG_LINES = [
    (1, NOW_NS - 3_000_000_000, "INFO collector: poll ok"),
    (2, NOW_NS - 2_000_000_000, "WARNING collector: slow Deco answer"),
    (2, NOW_NS - 1_000_000_000, "ERROR collector: Deco login rejected"),
]
STATS = {
    "cpu_stats": {"cpu_usage": {"total_usage": 2_000_000}, "system_cpu_usage": 100_000_000, "online_cpus": 4},
    "precpu_stats": {"cpu_usage": {"total_usage": 1_000_000}, "system_cpu_usage": 50_000_000},
    "memory_stats": {"usage": 60 * 1048576, "limit": 8 * 1073741824, "stats": {"inactive_file": 10 * 1048576}},
}


class FakeResponse:
    def __init__(self, status=200, body=None, content=b""):
        self.status_code, self._body, self.content = status, body, content
        self.text = "OK" if body is None and not content else json.dumps(body) if body is not None else ""

    def json(self):
        return self._body


class FakeDocker(dk.Docker):
    def __init__(self):
        super().__init__("http://fake", "hsh-")
        self.calls, self.down = [], False

    def _req(self, method, path, params=None, timeout=None):
        self.calls.append((method, path, dict(params or {})))
        if self.down:
            raise dk.DockerError("Docker unreachable (ConnectionError)", 503)
        if path == "/_ping":
            return FakeResponse()
        if path == "/containers/json":
            return FakeResponse(body=CONTAINERS)
        cid, action = path.split("/")[2], path.split("/")[3]
        if action == "json":
            return FakeResponse(body={"RestartCount": 1, "State": {
                "Status": "running", "ExitCode": 0, "OOMKilled": False, "StartedAt": rfc(NOW_NS - 3600 * 10**9),
                "Health": {"Status": "healthy", "Log": [{"Start": rfc(NOW_NS - 10**9), "ExitCode": 0, "Output": "ok"}]}},
                "HostConfig": {"RestartPolicy": {"Name": "unless-stopped"}}, "Config": {"Healthcheck": {}, "Tty": False}})
        if action == "stats":
            return FakeResponse(body=STATS)
        if action == "logs":
            since = params.get("since")
            since_ns = int(since.replace(".", "")) if since else 0
            raw = b"".join(frame(s, f"{rfc(ns)} {t}\n") for s, ns, t in LOG_LINES if ns >= since_ns)
            return FakeResponse(content=raw)
        if action == "restart":
            return FakeResponse(status=204)
        return FakeResponse(status=404)


class HelperTests(unittest.TestCase):
    def test_timestamps(self):
        self.assertEqual(dk.ts_to_ns("1970-01-01T00:00:01.5Z"), 1_500_000_000)
        self.assertEqual(dk.ts_to_ns("1970-01-01T00:00:01Z"), 1_000_000_000)
        self.assertEqual(dk.ts_to_ns("1970-01-01T01:00:00.000000001+01:00"), 1)
        self.assertEqual(dk.ns_to_since(1_500_000_007), "1.500000007")
        with self.assertRaises(ValueError):
            dk.ts_to_ns("garbage")

    def test_demux_and_parse(self):
        raw = frame(1, f"{rfc(NOW_NS)} hello\n") + frame(2, f"{rfc(NOW_NS + 1)} boom ERROR\n")
        self.assertEqual([s for s, _ in dk.demux(raw)], ["stdout", "stderr"])
        lines = dk.parse_logs(raw)
        self.assertEqual([(ln["stream"], ln["text"], ln["level"]) for ln in lines],
                         [("stdout", "hello", "info"), ("stderr", "boom ERROR", "crit")])
        self.assertEqual(len(dk.parse_logs(raw, after_ns=NOW_NS)), 1)  # strictly after the cursor
        tty = f"{rfc(NOW_NS)} plain\n".encode()
        self.assertEqual(dk.parse_logs(tty, tty=True)[0]["text"], "plain")

    def test_levels(self):
        self.assertEqual(dk.level_of('{"level":"error","msg":"x"}'), "crit")
        self.assertEqual(dk.level_of('{"level":"info","msg":"x"}'), "info")
        self.assertEqual(dk.level_of("2026 WARNING app: slow"), "warn")
        self.assertEqual(dk.level_of("Traceback (most recent call last):"), "crit")
        self.assertEqual(dk.level_of("GET /api/health 200"), "info")

    def test_cpu_mem(self):
        cpu, mem, limit = dk.cpu_mem(STATS)
        self.assertEqual(cpu, 2.0)                    # 1M of 50M system ticks = 2 % of the machine
        self.assertEqual(mem, 50 * 1048576)           # usage minus page cache
        self.assertEqual(limit, 8 * 1073741824)
        self.assertEqual(dk.cpu_mem({}), (None, None, None))

    def test_one_project_is_grouped_by_module(self):
        from app.views import group_stacks
        rows = [dk.summarize(container(f"hsh-hub-{s}-1", "hsh-hub", s, module=m), "hsh-")
                for s, m in (("dockerproxy", "system"), ("nook", "nook"), ("proxy", None), ("system", "system"), ("hub", None), ("chores", "chores"))]
        self.assertEqual([(g["stack"], len(g["containers"])) for g in group_stacks(rows)],
                         [("Hub", 2), ("Chores", 1), ("Reading Nook", 1), ("System", 2)])
        # The label groups; it doesn't let other projects in.
        self.assertIsNone(dk.summarize(container("x-1", "unrelated", "x", module="system"), "hsh-"))

    def test_scope_and_health(self):
        out = [dk.summarize(c, "hsh-") for c in CONTAINERS]
        self.assertIsNone(out[3])
        self.assertEqual(out[0]["health"], "healthy")
        self.assertIsNone(out[1]["health"])
        self.assertEqual(out[2]["stack"], "Hub")
        self.assertEqual(out[0]["stack"], "Network")                       # no label: named after its project
        self.assertEqual(dk.health_from_status("Up 3 s (health: starting)"), "starting")

    def restarts(self, *counts):
        """Restart alert count after samples 30 s apart, the last one taken now."""
        conn, now = sqlite3.connect(":memory:"), datetime(2027, 3, 10, 12, 0)
        self.addCleanup(conn.close)
        conn.executescript((Path(__file__).resolve().parent.parent / "migrations" / "001_init.sql").read_text(encoding="utf-8"))
        for i, n in enumerate(counts):
            ts = (now - timedelta(seconds=30 * (len(counts) - 1 - i))).isoformat(timespec="seconds")
            conn.execute("INSERT INTO samples (ts, name, project, service, state, restarts) VALUES (?, 'x', 'p', 's', 'running', ?)", (ts, n))
        return rules.restart_deltas(conn, now)["x"]

    def test_restart_counting(self):
        self.assertEqual(self.restarts(0, 1, 2, 3), 3)
        self.assertEqual(self.restarts(7, 7, 7), 0)                 # restarted long ago
        self.assertEqual(self.restarts(14, 15, 16, 0, 0), 0)        # replaced by a new container that's fine
        self.assertEqual(self.restarts(14, 16, 0, 1, 3), 3)         # replaced by one that also keeps failing
        self.assertEqual(self.restarts(0, 2, 4, *[4] * 8), 4)       # 4 minutes since the last one: too soon to tell
        self.assertEqual(self.restarts(0, 2, 4, *[4] * 10), 0)      # 5 minutes steady: recovered

    def test_rules(self):
        base = {"stack": "Network", "service": "x", "health": None, "exit_code": None, "oom": False}
        snap = {"ok": True, "at": "x", "containers": [
            dict(base, name="a", state="running", health="unhealthy"),
            dict(base, name="b", state="exited", exit_code=137),
            dict(base, name="c", state="exited", exit_code=0),
            dict(base, name="d", state="exited", exit_code=143),
            dict(base, name="e", state="running"),
            dict(base, name="f", state="restarting"),
        ]}
        got = {p["name"]: p["level"] for p in rules.problems(snap, {"e": 3})}
        self.assertEqual(got, {"a": "crit", "b": "crit", "e": "warn", "f": "crit"})
        alerts = rules.alerts(snap, {}, fresh=True)
        self.assertTrue(all(a["link"].startswith("c/") for a in alerts))
        self.assertEqual(rules.alerts({"ok": False}, {}, fresh=False)[0]["level"], "warn")


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.update(HSH_DATA_DIR=tempfile.mkdtemp(), HSH_SAMPLER="0", HUB_URL="http://hub.invalid")
        import app as app_pkg
        from app import views
        cls.pkg, cls.views = app_pkg, views
        cls.app = app_pkg.create_app()
        cls.app.testing = True
        cls.fake = FakeDocker()
        cls.app.extensions["docker"] = cls.fake
        cls.app.extensions["sampler"].docker = cls.fake
        cls.audits = []
        views.hub_verify_pin = lambda app, pin: ({"id": 1, "name": "Tester"}, None) if pin == "2468" else (None, ("Incorrect PIN", 401))
        views.hub_audit = lambda app, user, action, detail=None: cls.audits.append((user, action))
        cls.app.extensions["sampler"].sample_once()
        cls.app.extensions["sampler"].sample_once()

    def setUp(self):
        self.c = self.app.test_client()
        self.fake.calls.clear()
        self.fake.down = False

    def test_failed_reading_keeps_the_restart_count(self):
        sampler = self.app.extensions["sampler"]
        c = next(x for x in sampler.peek()["containers"] if x["name"] == "hsh-network-network-1")
        self.fake.down = True
        self.assertEqual(sampler._one(c)["restarts"], 1)

    def test_sampler_snapshot(self):
        snap = self.app.extensions["sampler"].peek()
        self.assertTrue(snap["ok"])
        names = [c["name"] for c in snap["containers"]]
        self.assertNotIn("unrelated-db-1", names)
        net = next(c for c in snap["containers"] if c["name"] == "hsh-network-network-1")
        self.assertEqual((net["cpu_pct"], net["restarts"], net["health"]), (2.0, 1, "healthy"))

    def test_pages(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("hsh-network-network-1", body)
        self.assertNotIn("unrelated-db-1", body)
        for tab in ("logs", "stats"):
            r = self.c.get(f"/c/hsh-network-network-1?tab={tab}")
            self.assertEqual(r.status_code, 200, tab)
        self.assertEqual(self.c.get("/c/unrelated-db-1").status_code, 404)
        self.assertEqual(self.c.get("/c/..%2Fetc").status_code, 404)

    def test_logs_api(self):
        r = self.c.get("/api/containers/hsh-network-network-collector-1/logs?tail=200")
        self.assertEqual(r.status_code, 200)
        lines = r.json["lines"]
        self.assertEqual([ln["level"] for ln in lines], ["info", "warn", "crit"])
        self.assertEqual(r.json["cursor"], str(LOG_LINES[-1][1]))
        # follow: nothing new after the last cursor
        r2 = self.c.get(f"/api/containers/hsh-network-network-collector-1/logs?since={r.json['cursor']}")
        self.assertEqual(r2.json["lines"], [])
        self.assertEqual(r2.json["cursor"], r.json["cursor"])
        self.assertEqual(self.c.get("/api/containers/hsh-network-network-1/logs?stream=bad").status_code, 400)
        self.assertEqual(self.c.get("/api/containers/unrelated-db-1/logs").status_code, 404)
        dl = self.c.get("/api/containers/hsh-network-network-1/logs.txt")
        self.assertIn("attachment", dl.headers["Content-Disposition"])
        self.assertIn("Deco login rejected", dl.get_data(as_text=True))

    def test_restart(self):
        url = "/api/containers/hsh-network-network-1/restart"
        self.assertEqual(self.c.post(url, json={"pin": "0000"}).status_code, 401)
        self.assertFalse(any(m == "POST" for m, _, _ in self.fake.calls))
        r = self.c.post(url, json={"pin": "2468"})
        self.assertEqual(r.status_code, 200, r.json)
        self.assertIn(("POST", "/containers/hsh-network-network-1-id/restart", {"t": "10"}), self.fake.calls)
        self.assertEqual(self.audits[-1], ("Tester", "restart hsh-network-network-1"))
        self.assertEqual(self.c.post("/api/containers/unrelated-db-1/restart", json={"pin": "2468"}).status_code, 404)

    def test_contract_never_calls_docker(self):
        for url in ("/api/health", "/api/widget", "/api/alerts", "/api/manifest"):
            self.assertEqual(self.c.get(url).status_code, 200, url)
        self.assertEqual(self.fake.calls, [], "hub-polled endpoints must read the snapshot only")
        self.assertEqual(self.c.get("/api/health").json["status"], "ok")
        w = self.c.get("/api/widget").json
        self.assertEqual(w["items"][0]["meta"], "3/3 running")
        self.assertEqual(self.c.get("/api/manifest").json["id"], "system")

    def test_docker_down(self):
        self.fake.down = True
        sampler = self.app.extensions["sampler"]
        saved = sampler.peek()
        try:
            sampler.sample_once()
            self.assertEqual(self.c.get("/api/health").json["status"], "degraded")
            self.assertEqual(self.c.get("/api/alerts").json[0]["level"], "warn")
            self.assertEqual(self.c.get("/").status_code, 200)  # page still renders from the snapshot
        finally:
            self.fake.down = False
            sampler._snap = saved

    def test_tools(self):
        listed = {t["name"]: t["tier"] for t in self.c.get("/api/tools").json}
        self.assertEqual(listed, {"list_containers": "read", "container_details": "read",
                                  "get_logs": "read", "search_logs": "read"})
        call = lambda name, args: self.c.post(f"/api/tools/{name}", json={"args": args, "context": {"client": "t"}})
        r = call("list_containers", {})
        self.assertEqual(len(r.json["result"]["containers"]), 3)
        r = call("get_logs", {"container": "network-collector", "level": "error"})
        self.assertEqual([ln["text"] for ln in r.json["result"]["lines"]], ["ERROR collector: Deco login rejected"])
        self.assertEqual(r.json["result"]["lines"][0]["stream"], "stderr")
        r = call("get_logs", {"container": "nope"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("hsh-hub-proxy-1", r.json["error"])
        r = call("search_logs", {"query": "deco"})
        self.assertGreaterEqual(r.json["result"]["total_matches"], 2)
        self.assertEqual(r.json["result"]["matches"][0]["text"], "ERROR collector: Deco login rejected")
        r = call("container_details", {"container": "hsh-network-network-1"})
        self.assertEqual(r.json["result"]["health_checks"][0]["output"], "ok")
        self.assertIsNotNone(r.json["result"]["last_hour"])
        blocked = self.c.get("/api/tools", headers={"X-Forwarded-For": "192.168.1.5"})
        self.assertEqual(blocked.status_code, 404)


if __name__ == "__main__":
    unittest.main()
