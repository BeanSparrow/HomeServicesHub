from flask import Blueprint, current_app, jsonify, render_template

from . import pins, registry

bp = Blueprint("views", __name__)


def dashboard_data(force: bool = False) -> dict:
    cfg = current_app.config
    snap = registry.snapshot(
        cfg["MODULES_FILE"], cfg["REGISTRY_TTL_SECONDS"], cfg["MODULE_TIMEOUT_SECONDS"], force=force
    )
    online = [m for m in snap["modules"] if m["online"]]
    alerts = [a for m in online for a in m["alerts"]]
    if pins.user_count() == 0:
        alerts.insert(0, {
            "module": "hub", "level": "info", "link": "/admin/setup",
            "text": "Add household members and PINs to finish setup.",
        })
    order = {"crit": 0, "warn": 1, "info": 2}
    alerts.sort(key=lambda a: order[a["level"]])
    return {
        "generated_at": snap["generated_at"],
        # Admin-placed modules get no tile, but their alerts still show above.
        "modules": [
            {k: m[k] for k in ("id", "path", "status", "manifest", "widget")}
            for m in online if m["placement"] == "dashboard"
        ],
        "alerts": alerts,
    }


@bp.get("/")
def dashboard():
    return render_template("dashboard.html", data=dashboard_data())


@bp.get("/manifest.webmanifest")
def webmanifest():
    """Lets Chrome on the tablet add a home-screen shortcut that opens fullscreen."""
    name = current_app.config["HOUSEHOLD_NAME"]
    resp = jsonify({
        "name": name, "short_name": name, "start_url": "/", "scope": "/",
        "display": "fullscreen", "orientation": "landscape",
        "background_color": "#f3f4f2", "theme_color": "#2f6f5e",
        "icons": [{"src": "/kit/app-icon.svg", "sizes": "any", "type": "image/svg+xml"}],
    })
    resp.mimetype = "application/manifest+json"
    return resp
