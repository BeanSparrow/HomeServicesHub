"""networkMonitor collector entry point.

  python -m collector            run the scheduler (container default)
  python -m collector --once     run every job once, print a summary, exit (verification)
  python -m collector --check    validate configuration and exit
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import signal
import sys

from .config import load_config
from .db import kv_set, migrate, session
from .jobs import Collector
from . import commands as cmd


def setup_logging():
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    for noisy in ("apscheduler.executors.default", "urllib3", "tplinkrouterc6u"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def run_once(collector: Collector) -> int:
    jobs = [collector.deco_nodes, collector.deco_clients, collector.deco_wlan, collector.deco_perf,
            collector.internet]
    mode = collector.cfg.lan_scan_mode
    tool = {"arp": "arp-scan", "ping": "fping"}.get(mode)
    if tool and shutil.which(tool):
        jobs.append(collector.lan_scan)
    elif tool:
        print(f"skip   lan_scan_{mode:<11}      -  {tool} not installed here "
              f"(normal on Windows; set LAN_SCAN_MODE=off for local runs)")
    failures = 0
    for job in jobs:
        out = job()
        failures += not out["ok"]
        status = "ok    " if out["ok"] else "FAILED"
        detail = out["result"] if out["ok"] else out["error"]
        print(f"{status} {out['job']:<16} {out['ms']:>6} ms  {json.dumps(detail, default=str)}")
    collector.deco.close()
    print(f"\n{len(jobs) - failures}/{len(jobs)} jobs succeeded. Database: {collector.cfg.db_path}")
    return 0 if failures == 0 else 4


def run_scheduler(collector: Collector) -> int:
    from apscheduler.executors.pool import ThreadPoolExecutor
    from apscheduler.schedulers.blocking import BlockingScheduler

    cfg = collector.cfg
    sched = BlockingScheduler(
        executors={"default": ThreadPoolExecutor(6)},
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 30},
    )
    collector.scheduler = sched
    add = lambda fn, seconds, **kw: sched.add_job(fn, "interval", seconds=seconds, id=fn.__name__,
                                                  next_run_time=kw.pop("start", None), **kw)
    from datetime import datetime, timedelta
    now = datetime.now().astimezone()  # timezone-aware, so the scheduler can't misread it
    # Stagger the Deco reads so they rarely queue behind each other on the session lock.
    add(collector.deco_nodes, cfg.deco_nodes_seconds, start=now + timedelta(seconds=1))
    add(collector.deco_clients, cfg.deco_clients_seconds, start=now + timedelta(seconds=8))
    add(collector.deco_wlan, cfg.deco_wlan_seconds, start=now + timedelta(seconds=15))
    add(collector.deco_perf, cfg.deco_perf_seconds, start=now + timedelta(seconds=20))
    add(collector.internet, cfg.internet_seconds, start=now + timedelta(seconds=2))
    if cfg.lan_scan_mode != "off":
        add(collector.lan_scan, cfg.lan_scan_seconds, start=now + timedelta(seconds=5))
    add(collector.commands, 2, start=now + timedelta(seconds=3))
    sched.add_job(collector.rollup, "cron", hour=3, minute=10, id="rollup")

    def stop(signum, _frame):
        logging.getLogger(__name__).info("Signal %s: shutting down", signum)
        sched.shutdown(wait=False)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    logging.getLogger(__name__).info(
        "Collector started: Deco %s, scan %s (%s), gateway %s", cfg.deco_host, cfg.scan_subnet,
        cfg.lan_scan_mode, cfg.gateway)
    try:
        sched.start()
    finally:
        collector.deco.close()
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="collector", description="networkMonitor collector")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true", help="run every job once and exit")
    group.add_argument("--check", action="store_true", help="validate configuration and exit")
    args = parser.parse_args(argv)

    setup_logging()
    cfg = load_config()
    problems = cfg.validate()
    if problems:
        for p in problems:
            print(f"config error: {p}", file=sys.stderr)
        return 1
    if args.check:
        print("Configuration OK")
        return 0

    applied = migrate(cfg.db_path)
    if applied:
        logging.getLogger(__name__).info("Applied migrations: %s", ", ".join(applied))
    with session(cfg.db_path) as conn:
        cmd.recover_stuck(conn)
        kv_set(conn, "collector.started", __import__("datetime").datetime.now().isoformat(timespec="seconds"))
        kv_set(conn, "deco.poll_seconds", cfg.deco_clients_seconds)
        kv_set(conn, "lan_scan.mode", cfg.lan_scan_mode)

    collector = Collector(cfg)
    return run_once(collector) if args.once else run_scheduler(collector)


if __name__ == "__main__":
    sys.exit(main())
