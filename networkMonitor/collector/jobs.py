"""Collector jobs. Each job opens its own DB connection and records a heartbeat in collector_status."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from datetime import datetime

from . import commands as cmd
from . import netcheck, parsers, rollup, store
from .config import Config
from .db import kv_set, now_iso, session
from .deco import DecoSession, DecoUnavailable
from .oui import OuiLookup

log = logging.getLogger(__name__)

ADAPT_WINDOW_S = 3600
ADAPT_MIN_SAMPLES = 20
ADAPT_STRETCH_ABOVE = 0.20
ADAPT_RESTORE_BELOW = 0.05
STRETCHED_SECONDS = 60


def heartbeat(conn, job: str, ok: bool, error: str | None, duration_ms: int, ts: datetime) -> None:
    stamp = now_iso(ts)
    conn.execute(
        "INSERT INTO collector_status (job, last_run, last_ok, last_error, duration_ms, consecutive_failures, runs, failures)"
        " VALUES (?, ?, ?, ?, ?, ?, 1, ?)"
        " ON CONFLICT(job) DO UPDATE SET last_run = excluded.last_run,"
        " last_ok = COALESCE(excluded.last_ok, collector_status.last_ok),"
        " last_error = excluded.last_error, duration_ms = excluded.duration_ms,"
        " consecutive_failures = CASE WHEN ? THEN 0 ELSE collector_status.consecutive_failures + 1 END,"
        " runs = collector_status.runs + 1, failures = collector_status.failures + excluded.failures",
        (job, stamp, stamp if ok else None, error, duration_ms, 0 if ok else 1, 0 if ok else 1, int(ok)),
    )


class AdaptiveInterval:
    """Stretch Deco polling to 60 s if >20 % of polls failed in the last hour; restore below 5 %."""

    def __init__(self, base_seconds: int):
        self.base = base_seconds
        self.current = base_seconds
        self.results: deque[tuple[float, bool]] = deque()
        self.changed_at = time.monotonic()

    def record(self, ok: bool, now: float | None = None) -> int | None:
        """Returns the new interval if it should change, else None."""
        now = now if now is not None else time.monotonic()
        self.results.append((now, ok))
        while self.results and now - self.results[0][0] > ADAPT_WINDOW_S:
            self.results.popleft()
        if len(self.results) < ADAPT_MIN_SAMPLES or self.base >= STRETCHED_SECONDS:
            return None
        rate = sum(1 for _, good in self.results if not good) / len(self.results)
        if self.current == self.base and rate > ADAPT_STRETCH_ABOVE:
            self.current, self.changed_at = STRETCHED_SECONDS, now
            self.results.clear()
            return self.current
        if self.current != self.base and rate < ADAPT_RESTORE_BELOW and now - self.changed_at >= ADAPT_WINDOW_S:
            self.current, self.changed_at = self.base, now
            self.results.clear()
            return self.current
        return None


class Collector:
    def __init__(self, cfg: Config, deco: DecoSession | None = None, oui: OuiLookup | None = None):
        self.cfg = cfg
        self.deco = deco or DecoSession(cfg.deco_host, cfg.deco_password, cfg.deco_timeout)
        self.oui = oui if oui is not None else OuiLookup(cfg.oui_file)
        self.outages = netcheck.OutageTracker()
        self.adaptive = AdaptiveInterval(cfg.deco_clients_seconds)
        self.scheduler = None  # set by __main__ for interval changes
        self._source_ok_lock = threading.Lock()
        self.last_source_ok: datetime | None = None

    # ----- plumbing -----

    def _mark_source_ok(self, ts: datetime):
        with self._source_ok_lock:
            if self.last_source_ok is None or ts > self.last_source_ok:
                self.last_source_ok = ts

    def run(self, job: str, fn) -> dict | None:
        """Run fn(conn, ts) with a heartbeat. Never raises (the scheduler must keep going)."""
        ts = datetime.now()
        start = time.perf_counter()
        ok, error, result = True, None, None
        try:
            with session(self.cfg.db_path) as conn:
                result = fn(conn, ts)
        except DecoUnavailable as exc:
            ok, error = False, f"{exc.kind}: {exc}"
            log.warning("%s: %s", job, error)
        except netcheck.ScanUnavailable as exc:  # expected condition (tool/privilege missing): no traceback
            ok, error = False, f"unavailable: {exc}"
            log.warning("%s: %s", job, error)
        except Exception as exc:
            ok, error = False, f"{type(exc).__name__}: {exc}"
            log.exception("%s failed", job)
        duration = round((time.perf_counter() - start) * 1000)
        try:
            with session(self.cfg.db_path) as conn:
                heartbeat(conn, job, ok, error, duration, ts)
        except Exception:
            log.exception("heartbeat write failed for %s", job)
        log.debug("%s %s in %d ms: %s", job, "ok" if ok else "FAILED", duration, result)
        return {"job": job, "ok": ok, "ms": duration, "result": result, "error": error}

    # ----- Deco jobs -----

    def deco_clients(self):
        def fn(conn, ts):
            clients = parsers.parse_clients(self.deco.read("clients"))
            counts = store.observe_devices(conn, clients, "deco", ts, self.oui)
            store.record_usage(conn, clients, ts)
            self._mark_source_ok(ts)
            counts["offline"] = store.sweep_offline(conn, ts, self.cfg.online_grace_seconds, self.last_source_ok)
            return counts
        out = self.run("deco_clients", fn)
        self._adapt(out["ok"])
        return out

    def deco_nodes(self):
        return self.run("deco_nodes", lambda conn, ts: store.observe_nodes(conn, parsers.parse_nodes(self.deco.read("nodes")), ts))

    def deco_wlan(self):
        def fn(conn, ts):
            wlan = parsers.parse_wlan(self.deco.read("wlan"))
            changed = store.observe_wifi(conn, wlan, ts)
            state = parsers.guest_state(wlan)
            if state == "on":
                log.error("Guest Wi-Fi is ON (policy: must be off)")
            return {"guest": state, "changed": changed}
        return self.run("deco_wlan", fn)

    def deco_perf(self):
        def fn(conn, ts):
            perf = parsers.parse_performance(self.deco.read("performance"))
            store.record_performance(conn, perf, ts)
            return perf
        return self.run("deco_perf", fn)

    def _adapt(self, ok: bool):
        new = self.adaptive.record(ok)
        if new is None:
            return
        log.warning("Deco poll interval -> %ss", new)
        try:
            with session(self.cfg.db_path) as conn:
                kv_set(conn, "deco.poll_seconds", new)
        except Exception:
            log.exception("could not record poll interval")
        if self.scheduler is not None:
            for job_id in ("deco_clients", "deco_nodes"):
                self.scheduler.reschedule_job(job_id, trigger="interval", seconds=new)

    # ----- network jobs -----

    def internet(self):
        def fn(conn, ts):
            result = netcheck.run_internet_check(self.cfg.gateway, self.cfg.ping_targets,
                                                 self.cfg.dns_test_host, self.cfg.icmp_privileged)
            netcheck.record_internet_check(conn, result, ts)
            outage = self.outages.update(conn, result, ts)
            return {**{k: result[k] for k in ("up", "gw_ms", "ext_ms", "dns_ms")}, "outage": outage}
        return self.run("internet", fn)

    def lan_scan(self):
        mode = self.cfg.lan_scan_mode

        def fn(conn, ts):
            if mode == "arp":
                found = netcheck.arp_scan(self.cfg.scan_subnet)
                counts = store.observe_devices(conn, found, "arp", ts, self.oui)
            else:
                ips = netcheck.ping_sweep(self.cfg.scan_subnet)
                counts = {"alive": len(ips), "refreshed": store.refresh_by_ip(conn, ips, ts)}
            self._mark_source_ok(ts)
            return counts
        return self.run(f"lan_scan_{mode}", fn)

    # ----- commands / maintenance -----

    def commands(self):
        """Run at most one queued command per tick."""
        with session(self.cfg.db_path) as conn:
            job = cmd.claim_next(conn)
        if job is None:
            return None

        def fn(conn, ts):
            log.info("Running command #%s %s (by %s)", job["id"], job["type"], job["requested_by"])
            try:
                if job["type"] == "speedtest":
                    try:
                        result = cmd.run_speedtest(self.cfg.speedtest_accept_license)
                    except Exception as exc:
                        cmd.record_speedtest(conn, job["requested_by"], ts, None, str(exc))
                        raise
                    cmd.record_speedtest(conn, job["requested_by"], ts, result, None)
                elif job["type"] == "reboot":
                    self.deco.reboot()
                    result = {"rebooted": True}
                else:
                    raise cmd.CommandError(f"unknown command type {job['type']!r}")
            except Exception as exc:
                cmd.finish(conn, job["id"], False, {"error": str(exc)})
                return {"id": job["id"], "ok": False, "error": str(exc)}
            cmd.finish(conn, job["id"], True, result)
            return {"id": job["id"], "ok": True, **result}
        return self.run("commands", fn)

    def rollup(self):
        return self.run("rollup", lambda conn, ts: rollup.run_rollup(conn, self.cfg.retention_days))
