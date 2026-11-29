"""Pages, JSON API and module contract."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from flask import Response, abort, jsonify, render_template, request

from . import MANIFEST, get_db, hub_audit, hub_verify_pin, rules
from .docker import DockerError, health_log, started_at, to_json

TAILS = (200, 500, 1000, 2000, 5000)
STREAMS = ("all", "stdout", "stderr")


# ---------- formatting ----------

def fmt_bytes(n) -> str:
    if n is None:
        return "–"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1024
    return "–"


def fmt_pct(p) -> str:
    return "–" if p is None else (f"{p:.1f}%" if p < 10 else f"{p:.0f}%")


def fmt_since(iso: str | None, now: datetime | None = None) -> str:
    if not iso:
        return "–"
    secs = int(((now or datetime.now()) - datetime.fromisoformat(iso)).total_seconds())
    if secs < 60:
        return f"{max(secs, 0)} s"
    mins = secs // 60
    if mins < 60:
        return f"{mins} min"
    hours = mins // 60
    if hours < 48:
        return f"{hours} h {mins % 60} min" if hours < 6 else f"{hours} h"
    return f"{hours // 24} days"


def state_kind(c: dict) -> str:
    """ok | warn | crit | off, for status dots and badges."""
    if c.get("health") == "unhealthy" or c.get("state") in ("restarting", "dead"):
        return "crit"
    if c.get("state") == "exited":
        return "off" if c.get("exit_code") in rules.PLANNED_EXIT and not c.get("oom") else "crit"
    if c.get("state") != "running":
        return "warn"
    if c.get("health") == "starting":
        return "warn"
    return "ok"


# ---------- data ----------

def merged(app) -> tuple[list[dict], str | None]:
    """Live state from Docker plus the latest sampled stats. Returns (containers, error)."""
    snap = app.extensions["sampler"].peek()
    stats = {c["name"]: c for c in snap.get("containers") or []}
    try:
        live = app.extensions["docker"].containers()
    except DockerError as exc:
        return [dict(c, kind=state_kind(c)) for c in stats.values()], str(exc)
    out = []
    for c in live:
        s = stats.get(c["name"], {})
        row = dict(c, cpu_pct=s.get("cpu_pct"), mem_bytes=s.get("mem_bytes"), mem_limit=s.get("mem_limit"),
                   restarts=s.get("restarts", 0), exit_code=s.get("exit_code"), oom=s.get("oom", False),
                   started_at=s.get("started_at"))
        if c["state"] != "running":
            row.update(cpu_pct=None, mem_bytes=None)
        row["kind"] = state_kind(row)
        out.append(row)
    return out, None


def group_stacks(containers: list[dict]) -> list[dict]:
    stacks: dict[str, dict] = {}
    for c in containers:
        st = stacks.setdefault(c["project"], {"project": c["project"], "stack": c["stack"], "containers": []})
        st["containers"].append(c)
    order = {"hsh-hub": 0}
    return sorted(stacks.values(), key=lambda s: (order.get(s["project"], 1), s["stack"]))


def series(conn, name: str, column: str, hours: float, now: datetime) -> list[list]:
    since = (now - timedelta(hours=hours)).isoformat(timespec="seconds")
    return [[r[0], r[1]] for r in conn.execute(
        f"SELECT ts, {column} FROM samples WHERE name = ? AND ts >= ? ORDER BY ts", (name, since))]


def sparklines(conn, names: list[str], now: datetime) -> dict[str, str]:
    out = {}
    for n in names:
        pts = series(conn, n, "cpu_pct", 1, now)
        if len(pts) >= 2:
            out[n] = to_json({"type": "line", "compact": True, "height": 28, "unit": "%",
                              "series": [{"label": "CPU", "points": pts}]})
    return out


def require_container(app, name: str) -> dict:
    try:
        return app.extensions["docker"].find(name)
    except DockerError as exc:
        abort(exc.status, description=str(exc))


def register(app):
    app.jinja_env.filters.update(bytes=fmt_bytes, pct=fmt_pct, since=fmt_since)

    @app.errorhandler(DockerError)
    def docker_error(exc):
        if request.path.startswith("/api/"):
            return jsonify(error=str(exc)), exc.status
        return render_template("error.html", message=str(exc)), exc.status

    # ----- pages -----

    @app.get("/")
    def overview():
        containers, error = merged(app)
        now = datetime.now()
        return render_template("overview.html", stacks=group_stacks(containers), error=error,
                               spark=sparklines(get_db(), [c["name"] for c in containers], now),
                               snap=app.extensions["sampler"].peek(), now=now,
                               total=len(containers), running=sum(c["state"] == "running" for c in containers))

    @app.get("/c/<name>")
    def container_page(name):
        c = require_container(app, name)
        ins = app.extensions["docker"].inspect(c["id"])
        st = ins.get("State") or {}
        snap = {x["name"]: x for x in app.extensions["sampler"].peek().get("containers") or []}.get(name, {})
        detail = dict(c, restarts=int(ins.get("RestartCount") or 0), exit_code=st.get("ExitCode"),
                      oom=bool(st.get("OOMKilled")), started_at=started_at(ins), state=st.get("Status", c["state"]),
                      health=(st.get("Health") or {}).get("Status") or c["health"],
                      cpu_pct=snap.get("cpu_pct"), mem_bytes=snap.get("mem_bytes"), mem_limit=snap.get("mem_limit"),
                      restart_policy=((ins.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name", ""),
                      has_healthcheck=bool((ins.get("Config") or {}).get("Healthcheck")),
                      tty=bool((ins.get("Config") or {}).get("Tty")))
        detail["kind"] = state_kind(detail)
        conn, now = get_db(), datetime.now()
        cpu = series(conn, name, "cpu_pct", 24, now)
        mem = [[t, round(v / 1048576, 1) if v is not None else None] for t, v in series(conn, name, "mem_bytes", 24, now)]
        charts = {
            "cpu": to_json({"type": "line", "unit": "%", "series": [{"label": "CPU", "points": cpu}]}),
            "mem": to_json({"type": "line", "unit": "MB", "series": [{"label": "Memory", "points": mem,
                                                                       "color": "#5b6cc2"}]}),
        }
        tab = request.args.get("tab", "logs")
        return render_template("container.html", c=detail, checks=health_log(ins, 8), charts=charts,
                               has_samples=len(cpu) >= 2, tab=tab if tab in ("logs", "stats") else "logs",
                               tails=TAILS, now=now, self_stack=c["project"] == app.config["PREFIX"] + "system")

    # ----- JSON API -----

    @app.get("/api/containers")
    def api_containers():
        containers, error = merged(app)
        return jsonify(containers=containers, error=error)

    @app.get("/api/containers/<name>/logs")
    def api_logs(name):
        c = require_container(app, name)
        stream = request.args.get("stream", "all")
        if stream not in STREAMS:
            return jsonify(error="stream must be all, stdout or stderr"), 400
        try:
            tail = int(request.args.get("tail", 500))
            since = int(request.args["since"]) if request.args.get("since") else None
        except ValueError:
            return jsonify(error="tail and since must be integers"), 400
        tail = max(1, min(tail, 5000))
        if since:  # follow: everything after the cursor, capped
            lines = app.extensions["docker"].logs(c["id"], tail=1000, since_ns=since, stream=stream)
        else:
            lines = app.extensions["docker"].logs(c["id"], tail=tail, stream=stream)
        cursor = lines[-1]["ns"] if lines else since
        return jsonify(lines=lines, cursor=str(cursor) if cursor else None, state=c["state"])

    @app.get("/api/containers/<name>/logs.txt")
    def api_logs_download(name):
        c = require_container(app, name)
        lines = app.extensions["docker"].logs(c["id"], tail="all", timeout=60)
        body = "".join(f"{ln['ts']} {ln['stream']:6} {ln['text']}\n" for ln in lines)
        stamp = datetime.now().strftime("%Y%m%d-%H%M")
        return Response(body, mimetype="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.log"'})

    @app.post("/api/containers/<name>/restart")
    def api_restart(name):
        body = request.get_json(silent=True) or {}
        user, err = hub_verify_pin(app, str(body.get("pin", "")))
        if err:
            return jsonify(error=err[0]), err[1]
        c = require_container(app, name)
        hub_audit(app, user["name"], f"restart {name}", f"{c['stack']} · {c['service']} (was {c['state']})")
        app.extensions["docker"].restart(c["id"])
        return jsonify(ok=True, user=user, name=name)

    # ----- module contract (never calls Docker or the hub; see ARCHITECTURE.md §5) -----

    @app.get("/api/health")
    def health():
        try:
            get_db().execute("SELECT 1")
        except sqlite3.Error as exc:
            return jsonify(status="down", detail=str(exc)), 503
        sampler = app.extensions["sampler"]
        snap = sampler.peek()
        if snap["at"] is None:
            return jsonify(status="ok", detail="starting")
        if snap["ok"] is False:
            return jsonify(status="degraded", detail="Docker unreachable")
        if not sampler.fresh():
            return jsonify(status="degraded", detail="stats out of date")
        return jsonify(status="ok", detail="")

    @app.get("/api/manifest")
    def manifest():
        return jsonify(MANIFEST)

    @app.get("/api/widget")
    def widget():
        snap = app.extensions["sampler"].peek()
        cs = snap.get("containers") or []
        if snap["ok"] is False:
            return jsonify(type="status", items=[{"label": "Docker", "state": "crit", "meta": "unreachable"}])
        if not cs:
            return jsonify(type="status", items=[], empty="Collecting container stats…")
        running = sum(c["state"] == "running" for c in cs)
        unhealthy = sum(c.get("health") == "unhealthy" for c in cs)
        problems = rules.problems(snap, rules.restart_deltas(get_db(), datetime.now()))
        cpu = sum(c["cpu_pct"] or 0 for c in cs)
        mem = sum(c["mem_bytes"] or 0 for c in cs)
        return jsonify(type="status", items=[
            {"label": "Containers", "state": "ok" if running == len(cs) else "warn", "meta": f"{running}/{len(cs)} running"},
            {"label": "Health", "state": "crit" if unhealthy or problems else "ok",
             "meta": f"{unhealthy} unhealthy" if unhealthy else (f"{len(problems)} issue{'s' if len(problems) != 1 else ''}"
                                                               if problems else "All good")},
            {"label": "CPU", "state": "warn" if cpu >= 80 else "ok", "meta": fmt_pct(cpu)},
            {"label": "Memory", "state": "ok", "meta": fmt_bytes(mem)},
        ])

    @app.get("/api/alerts")
    def alerts():
        sampler = app.extensions["sampler"]
        snap = sampler.peek()
        return jsonify(rules.alerts(snap, rules.restart_deltas(get_db(), datetime.now()), sampler.fresh()))
