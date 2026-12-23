"""Background sampler: every N seconds, record state, health, CPU, memory and restart count for each
HSH container, and keep the latest round in memory.

The hub polls this module's contract endpoints. They read `peek()` and never call Docker, so a slow
or unreachable Docker can't make the hub's dashboard wait.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from .docker import Docker, DockerError, cpu_mem, started_at

log = logging.getLogger(__name__)


class Sampler:
    def __init__(self, docker: Docker, db_path, interval: float = 30, retention_hours: float = 48):
        self.docker, self.db_path = docker, db_path
        self.interval, self.retention_hours = interval, retention_hours
        self._lock = threading.Lock()
        self._snap = {"at": None, "ok": None, "error": None, "containers": []}
        self._pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="stats")
        self._last_prune = 0.0

    # ----- reading -----

    def peek(self) -> dict:
        with self._lock:
            return self._snap

    def fresh(self) -> bool:
        snap = self.peek()
        if not snap["at"]:
            return False
        age = (datetime.now() - datetime.fromisoformat(snap["at"])).total_seconds()
        return age < self.interval * 3 + 5

    # ----- sampling -----

    def _one(self, c: dict) -> dict:
        # If Docker doesn't answer below, keep the last known count: 0 would look like a new container.
        known = next((p["restarts"] for p in self.peek()["containers"] if p["id"] == c["id"]), 0)
        row = dict(c, cpu_pct=None, mem_bytes=None, mem_limit=None, restarts=known, exit_code=None,
                   oom=False, started_at=None)
        try:
            ins = self.docker.inspect(c["id"])
            st = ins.get("State") or {}
            row.update(restarts=int(ins.get("RestartCount") or 0), exit_code=st.get("ExitCode"),
                       oom=bool(st.get("OOMKilled")), started_at=started_at(ins),
                       state=st.get("Status") or c["state"],
                       health=((st.get("Health") or {}).get("Status")) or c["health"])
            if row["state"] == "running":
                row["cpu_pct"], row["mem_bytes"], row["mem_limit"] = cpu_mem(self.docker.stats(c["id"]))
        except DockerError as exc:
            log.warning("sample of %s incomplete: %s", c["name"], exc)
        return row

    def sample_once(self) -> dict:
        ts = datetime.now().isoformat(timespec="seconds")
        try:
            containers = self.docker.containers()
        except DockerError as exc:
            log.warning("sampler: %s", exc)
            with self._lock:
                self._snap = dict(self._snap, ok=False, error=str(exc), at=ts)
                return self._snap
        rows = list(self._pool.map(self._one, containers))
        conn = sqlite3.connect(self.db_path, timeout=10)
        try:
            conn.executemany(
                "INSERT INTO samples (ts, name, project, service, state, health, cpu_pct, mem_bytes, mem_limit,"
                " restarts, exit_code) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [(ts, r["name"], r["project"], r["service"], r["state"], r["health"], r["cpu_pct"],
                  r["mem_bytes"], r["mem_limit"], r["restarts"], r["exit_code"]) for r in rows])
            if time.time() - self._last_prune > 3600:
                cutoff = (datetime.now() - timedelta(hours=self.retention_hours)).isoformat(timespec="seconds")
                conn.execute("DELETE FROM samples WHERE ts < ?", (cutoff,))
                self._last_prune = time.time()
            conn.commit()
        finally:
            conn.close()
        with self._lock:
            self._snap = {"at": ts, "ok": True, "error": None, "containers": rows}
            return self._snap

    def start(self) -> None:
        def loop():
            while True:
                started = time.time()
                try:
                    self.sample_once()
                except Exception:  # never let the sampler die
                    log.exception("sampler round failed")
                time.sleep(max(1.0, self.interval - (time.time() - started)))

        threading.Thread(target=loop, name="sampler", daemon=True).start()
