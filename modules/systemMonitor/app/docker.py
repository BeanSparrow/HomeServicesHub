"""Small Docker Engine API client (through the filtered socket proxy) plus pure parsing helpers.

Only HSH containers are visible: compose projects whose name starts with the configured prefix.
They are grouped by the module named in their `hsh.module` label; the rest by project.
Every per-container call resolves the name through `find()` first, so the scope is enforced here
even though the socket proxy can't filter by label.
"""
from __future__ import annotations

import json
import re
import struct
from datetime import datetime, timezone

import requests

PROJECT_LABEL = "com.docker.compose.project"
SERVICE_LABEL = "com.docker.compose.service"
MODULE_LABEL = "hsh.module"             # set in each module's compose.yaml
NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
HEALTH_RE = re.compile(r"\((healthy|unhealthy|health: starting)\)")

# Display names; anything else is title-cased.
STACK_NAMES = {"hub": "Hub", "network": "Network", "mcp": "AI Access", "system": "System", "template": "Template",
               "nook": "Reading Nook", "life": "Our Life"}


class DockerError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


# ---------- pure helpers (unit-tested) ----------

def stack_label(module: str) -> str:
    return STACK_NAMES.get(module, module.replace("-", " ").title() or module)


def health_from_status(status_text: str) -> str | None:
    """'Up 5 minutes (healthy)' -> 'healthy'; no healthcheck -> None."""
    m = HEALTH_RE.search(status_text or "")
    if not m:
        return None
    return "starting" if m.group(1) == "health: starting" else m.group(1)


def summarize(c: dict, prefix: str) -> dict | None:
    """Docker /containers/json entry -> our summary, or None if it isn't an HSH container."""
    labels = c.get("Labels") or {}
    project = labels.get(PROJECT_LABEL, "")
    if not project.startswith(prefix):
        return None
    names = c.get("Names") or [""]
    name = names[0].lstrip("/")
    module = labels.get(MODULE_LABEL) or project[len(prefix):] or project
    return {
        "id": c.get("Id", "")[:64],
        "name": name,
        "project": project,
        "module": module,
        "stack": stack_label(module),
        "service": labels.get(SERVICE_LABEL, name),
        "image": c.get("Image", ""),
        "state": c.get("State", ""),
        "status_text": c.get("Status", ""),
        "health": health_from_status(c.get("Status", "")),
        "created": c.get("Created"),
    }


def ts_to_ns(ts: str) -> int:
    """RFC 3339 (nanosecond precision, 'Z' or offset) -> integer nanoseconds since the epoch."""
    ts = ts.strip()
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$", ts)
    if not m:
        raise ValueError(f"bad timestamp {ts!r}")
    base, frac, tz = m.groups()
    dt = datetime.fromisoformat(base + ("+00:00" if tz == "Z" else tz))
    return int(dt.timestamp()) * 1_000_000_000 + int((frac or "0").ljust(9, "0"))


def ns_to_local_iso(ns: int) -> str:
    """Nanoseconds -> local wall time ISO string with milliseconds (container TZ)."""
    dt = datetime.fromtimestamp(ns / 1e9, tz=timezone.utc).astimezone()
    return dt.replace(tzinfo=None).isoformat(timespec="milliseconds")


def ns_to_since(ns: int) -> str:
    """Docker's `since` parameter format: seconds.nanoseconds."""
    return f"{ns // 1_000_000_000}.{ns % 1_000_000_000:09d}"


_LEVEL_JSON = re.compile(r'"level"\s*:\s*"(\w+)"', re.I)
_LEVEL_CRIT = re.compile(r"\b(CRITICAL|FATAL|ERROR|Traceback|Exception|panic)\b")
_LEVEL_WARN = re.compile(r"\b(WARN|WARNING)\b")
_LEVEL_DEBUG = re.compile(r"\bDEBUG\b")


def level_of(text: str) -> str:
    """Best-effort level from a log line: crit | warn | info | debug."""
    m = _LEVEL_JSON.search(text)  # Caddy / HAProxy-style JSON logs
    if m:
        lv = m.group(1).lower()
        return {"error": "crit", "fatal": "crit", "panic": "crit", "warn": "warn", "warning": "warn",
                "debug": "debug"}.get(lv, "info")
    if _LEVEL_CRIT.search(text):
        return "crit"
    if _LEVEL_WARN.search(text):
        return "warn"
    if _LEVEL_DEBUG.search(text):
        return "debug"
    return "info"


def demux(raw: bytes, tty: bool = False) -> list[tuple[str, bytes]]:
    """Split Docker's multiplexed log stream into (stream, payload) frames.

    Without a TTY each frame is: 1 byte stream (1=stdout, 2=stderr), 3 zero bytes, 4-byte big-endian length.
    With a TTY the stream is raw stdout.
    """
    if tty or (raw and raw[0] not in (0, 1, 2)):
        return [("stdout", raw)]
    out, i, n = [], 0, len(raw)
    while i + 8 <= n:
        kind, size = raw[i], struct.unpack(">I", raw[i + 4:i + 8])[0]
        out.append(("stderr" if kind == 2 else "stdout", raw[i + 8:i + 8 + size]))
        i += 8 + size
    return out


def parse_logs(raw: bytes, tty: bool = False, after_ns: int | None = None) -> list[dict]:
    """Docker logs (timestamps=1) -> [{ns, ts, stream, level, text}], oldest first, only lines after after_ns."""
    lines = []
    for stream, payload in demux(raw, tty):
        for row in payload.decode("utf-8", "replace").splitlines():
            stamp, _, text = row.partition(" ")
            try:
                ns = ts_to_ns(stamp)
            except ValueError:  # continuation of a long line, or no timestamp
                if lines:
                    lines[-1]["text"] += "\n" + row
                continue
            if after_ns is not None and ns <= after_ns:
                continue
            text = text.rstrip("\r")
            lines.append({"ns": ns, "ts": ns_to_local_iso(ns), "stream": stream, "level": level_of(text), "text": text})
    return lines


def cpu_mem(stats: dict) -> tuple[float | None, int | None, int | None]:
    """Docker stats (stream=false) -> (cpu % of the whole machine, memory bytes, memory limit)."""
    cpu = None
    try:
        c, p = stats["cpu_stats"], stats["precpu_stats"]
        cpu_delta = c["cpu_usage"]["total_usage"] - p["cpu_usage"]["total_usage"]
        sys_delta = c["system_cpu_usage"] - p["system_cpu_usage"]
        if sys_delta > 0 and cpu_delta >= 0:
            cpu = round(cpu_delta / sys_delta * 100, 2)
    except (KeyError, TypeError):
        cpu = None
    mem = limit = None
    m = stats.get("memory_stats") or {}
    if "usage" in m:
        s = m.get("stats") or {}
        # Same as `docker stats`: subtract page cache (cgroup v2: inactive_file, v1: total_inactive_file / cache).
        cache = s.get("inactive_file", s.get("total_inactive_file", s.get("cache", 0))) or 0
        mem = max(int(m["usage"]) - int(cache), 0)
        limit = int(m["limit"]) if m.get("limit") else None
    return cpu, mem, limit


# ---------- client ----------

class Docker:
    def __init__(self, base_url: str, prefix: str = "hsh-", timeout: float = 5):
        self.base, self.prefix, self.timeout = base_url.rstrip("/"), prefix, timeout
        self.session = requests.Session()

    def _req(self, method: str, path: str, params=None, timeout=None) -> requests.Response:
        try:
            r = self.session.request(method, f"{self.base}{path}", params=params, timeout=timeout or self.timeout)
        except requests.RequestException as exc:
            raise DockerError(f"Docker unreachable ({type(exc).__name__})", 503) from exc
        if r.status_code == 404:
            raise DockerError("Container not found", 404)
        if r.status_code == 403:
            raise DockerError("Blocked by the Docker socket proxy", 403)
        if r.status_code >= 400:
            raise DockerError(f"Docker error HTTP {r.status_code}: {r.text[:200]}", 502)
        return r

    def ping(self) -> bool:
        return self._req("GET", "/_ping", timeout=3).text.strip() == "OK"

    def containers(self) -> list[dict]:
        """All HSH containers (any state), sorted by module then service."""
        data = self._req("GET", "/containers/json", params={"all": "1"}).json()
        out = [s for s in (summarize(c, self.prefix) for c in data) if s]
        return sorted(out, key=lambda s: (s["module"], s["service"], s["name"]))

    def find(self, name: str) -> dict:
        """Resolve a container name within the HSH scope, or raise 404."""
        if not NAME_RE.match(name or ""):
            raise DockerError("Container not found", 404)
        for c in self.containers():
            if c["name"] == name:
                return c
        raise DockerError("Container not found", 404)

    def inspect(self, cid: str) -> dict:
        return self._req("GET", f"/containers/{cid}/json").json()

    def stats(self, cid: str) -> dict:
        # stream=false waits for two readings (~1-2 s) so precpu_stats is filled in.
        return self._req("GET", f"/containers/{cid}/stats", params={"stream": "false"}, timeout=10).json()

    def logs(self, cid: str, tail: int | str = 500, since_ns: int | None = None, stream: str = "all",
             tty: bool = False, timeout: float = 15) -> list[dict]:
        params = {"stdout": "1" if stream in ("all", "stdout") else "0",
                  "stderr": "1" if stream in ("all", "stderr") else "0",
                  "timestamps": "1", "tail": str(tail)}
        if since_ns:
            params["since"] = ns_to_since(since_ns)
        raw = self._req("GET", f"/containers/{cid}/logs", params=params, timeout=timeout).content
        return parse_logs(raw, tty=tty, after_ns=since_ns)

    def restart(self, cid: str, stop_timeout: int = 10) -> None:
        self._req("POST", f"/containers/{cid}/restart", params={"t": str(stop_timeout)}, timeout=stop_timeout + 30)


def health_log(inspect: dict, limit: int = 5) -> list[dict]:
    """Most recent health-check results from an inspect payload, newest first."""
    entries = (((inspect.get("State") or {}).get("Health") or {}).get("Log") or [])[-limit:]
    out = []
    for e in reversed(entries):
        start = e.get("Start", "")
        try:
            ts = ns_to_local_iso(ts_to_ns(re.sub(r"(\.\d{9})\d+", r"\1", start)))
        except ValueError:
            ts = start
        out.append({"ts": ts, "exit_code": e.get("ExitCode"), "output": (e.get("Output") or "").strip()[:500]})
    return out


def started_at(inspect: dict) -> str | None:
    raw = (inspect.get("State") or {}).get("StartedAt") or ""
    if not raw or raw.startswith("0001-"):
        return None
    try:
        return ns_to_local_iso(ts_to_ns(re.sub(r"(\.\d{9})\d+", r"\1", raw)))
    except ValueError:
        return None


def to_json(obj) -> str:
    return json.dumps(obj, separators=(",", ":"))
