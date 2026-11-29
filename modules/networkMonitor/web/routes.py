"""Pages, JSON actions and the hub module contract."""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

from flask import abort, current_app, flash, jsonify, redirect, render_template, request, url_for

from . import MANIFEST, actions, data, get_db, hub, now

FILTERS = {
    "all": "All", "online": "Online", "offline": "Offline", "new": "New",
    "2g": "2.4 GHz", "5g": "5 GHz", "private": "Private MAC",
}


def chart(**opts) -> str:
    return json.dumps(opts)


def register(app):
    # ------------------------------------------------------------------ contract

    @app.get("/api/manifest")
    def manifest():
        return jsonify(MANIFEST)

    @app.get("/api/health")
    def health():
        try:
            result = data.health(get_db(), now())
        except sqlite3.Error as exc:
            return jsonify(status="down", detail=f"database: {exc}"), 503
        return jsonify(result)

    @app.get("/api/widget")
    def widget():
        return jsonify(data.widget(get_db(), now()))

    @app.get("/api/alerts")
    def alerts():
        return jsonify(data.alerts(get_db(), now()))

    # ------------------------------------------------------------------ pages

    def common(active: str) -> dict:
        conn = get_db()
        return {"active": active, "alerts": data.alerts(conn, now()),
                "new_count": data._scalar(conn, "SELECT COUNT(*) FROM devices WHERE known = 0") or 0}

    @app.get("/")
    def overview():
        conn, t = get_db(), now()
        devices = data.device_rows(conn)
        net = data.internet_now(conn, t)
        day_ago = t - timedelta(hours=24)
        bands = [[o["start"], o["end"]] for o in data.outages(conn, since=day_ago)]
        return render_template(
            "overview.html", **common("overview"),
            net=net, nodes=data.nodes(conn), wifi=data.wifi(conn, t), deco=data.deco_health(conn),
            counts=data.device_counts(devices),
            latency_chart=chart(type="line", unit="ms", height=170, bands=bands, xMin=data.iso(day_ago), xMax=data.iso(t),
                                series=[{"label": "Latency", "points": data.latency_series(conn, day_ago, "10min")}],
                                empty="Collecting latency data…"),
            collector=data.collector_state(conn, t),
        )

    @app.get("/devices")
    def devices():
        conn = get_db()
        rows = data.device_rows(conn)
        current = request.args.get("filter", "all")
        if current not in FILTERS:
            current = "all"
        return render_template("devices.html", **common("devices"), devices=rows, counts=data.device_counts(rows),
                               filters=FILTERS, current=current)

    @app.get("/devices/<mac>")
    def device(mac):
        conn = get_db()
        d = data.device_detail(conn, mac, now())
        if d is None:
            abort(404)
        usage_chart = chart(type="bars", height=150, empty="No traffic recorded in the last 24 h",
                            series=[{"label": "Down (avg)", "points": d["usage"]},
                                    {"label": "Up (avg)", "points": d["usage_up"]}])
        return render_template("device.html", **common("devices"), d=d, types=data.DEVICE_TYPES,
                               members=hub.member_names(), usage_chart=usage_chart)

    @app.post("/devices/<mac>")
    def device_save(mac):
        conn = get_db()
        if conn.execute("SELECT 1 FROM devices WHERE mac = ?", (mac,)).fetchone() is None:
            abort(404)
        f = request.form
        dtype = f.get("type") if f.get("type") in data.DEVICE_TYPES else None  # ignore bad values from the form
        actions.update_device(conn, mac, name=f.get("name"), owner=f.get("owner"), notes=f.get("notes"),
                              type=dtype, known=bool(f.get("known")))
        flash("Saved", "ok")
        return redirect(url_for("device", mac=mac))

    @app.get("/internet")
    def internet():
        conn, t = get_db(), now()
        span = request.args.get("span", "24h")
        since = t - (timedelta(days=7) if span == "7d" else timedelta(hours=24))
        series = data.latency_series(conn, since, "hour" if span == "7d" else "10min")
        bands = [[o["start"], o["end"]] for o in data.outages(conn, since=since, limit=200)]
        tests = data.speedtests(conn)
        ok_tests = [s for s in reversed(tests) if s["status"] == "ok"]
        return render_template(
            "internet.html", **common("internet"), span=span,
            net=data.internet_now(conn, t),
            uptime={"24h": data.uptime(conn, t - timedelta(hours=24)), "7d": data.uptime(conn, t - timedelta(days=7)),
                    "90d": data.uptime(conn, t - timedelta(days=90))},
            outage_count_30d=len(data.outages(conn, since=t - timedelta(days=30), limit=1000)),
            latency_chart=chart(type="line", unit="ms", height=200, bands=bands, xMin=data.iso(since), xMax=data.iso(t),
                                series=[{"label": "Latency", "points": series}], empty="Collecting latency data…"),
            speed_chart=chart(type="line", unit="Mbps", height=180, empty="No speed tests yet",
                              series=[{"label": "Download", "points": [[s["ts"], s["down_mbps"]] for s in ok_tests]},
                                      {"label": "Upload", "color": "#5b6cc2",
                                       "points": [[s["ts"], s["up_mbps"]] for s in ok_tests]}]),
            outages=data.outages(conn), tests=tests,
            pending=data.pending_command(conn, "speedtest"),
            speedtest_enabled=current_app.config["SPEEDTEST_ENABLED"],
        )

    @app.get("/system")
    def system():
        conn, t = get_db(), now()
        series = data.deco_series(conn, t - timedelta(hours=24))
        return render_template(
            "system.html", **common("system"),
            jobs=sorted(data.job_status(conn).values(), key=lambda j: j["job"]), kv=data.kv(conn),
            nodes=data.nodes(conn), wifi=data.wifi(conn, t), collector=data.collector_state(conn, t),
            wifi_history=[dict(r) for r in conn.execute("SELECT * FROM wifi_state ORDER BY id DESC LIMIT 8")],
            commands=[dict(r) for r in conn.execute("SELECT * FROM commands ORDER BY id DESC LIMIT 8")],
            pending_reboot=data.pending_command(conn, "reboot"),
            deco_chart=chart(type="line", unit="%", height=150, empty="Collecting Deco load…",
                             series=[{"label": "CPU", "points": series["cpu"]},
                                     {"label": "Memory", "color": "#5b6cc2", "points": series["mem"]}]),
        )

    # ------------------------------------------------------------------ actions (JSON)

    @app.errorhandler(actions.ActionError)
    def action_error(exc):
        return jsonify(error=str(exc)), exc.status

    @app.post("/api/devices/known-all")
    def mark_all_known():
        return jsonify(ok=True, updated=actions.mark_all_known(get_db()))

    @app.post("/api/devices/<mac>/forget")
    def forget_device(mac):
        body = request.get_json(silent=True) or {}
        user, err = hub.verify_pin(str(body.get("pin", "")))
        if err:
            return jsonify(error=err[0]), err[1]
        name = actions.forget_device(get_db(), mac)
        hub.audit(user["name"], "forget device", f"{name} ({mac})")
        return jsonify(ok=True, user=user, redirect=url_for("devices"))

    @app.post("/api/speedtest")
    def queue_speedtest():
        if not current_app.config["SPEEDTEST_ENABLED"]:
            return jsonify(error="Speed tests are disabled (SPEEDTEST_ACCEPT_LICENSE is not true)"), 409
        cid, already = actions.queue_command(get_db(), "speedtest", "Household", now(), reuse_pending=True)
        return jsonify(id=cid, status="queued", already=already), 200 if already else 202

    @app.post("/api/reboot")
    def queue_reboot():
        body = request.get_json(silent=True) or {}
        user, err = hub.verify_pin(str(body.get("pin", "")))
        if err:
            return jsonify(error=err[0]), err[1]
        cid, _ = actions.queue_command(get_db(), "reboot", user["name"], now(), reuse_pending=False)
        hub.audit(user["name"], "reboot mesh", "queued whole-mesh reboot")
        return jsonify(ok=True, id=cid, user=user), 202

    @app.get("/api/commands/<int:cid>")
    def command_status(cid):
        row = get_db().execute("SELECT id, type, status, result, finished_at FROM commands WHERE id = ?", (cid,)).fetchone()
        if row is None:
            return jsonify(error="not found"), 404
        out = dict(row)
        out["result"] = json.loads(out["result"]) if out["result"] else None
        return jsonify(out)
