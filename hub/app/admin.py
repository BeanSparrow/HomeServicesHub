"""Admin pages: first-run setup, PIN unlock, module status, household members, activity log."""
import shutil
import time
from functools import wraps

from flask import (Blueprint, current_app, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from . import pins, registry
from .db import audit, get_db

bp = Blueprint("admin", __name__, url_prefix="/admin")

DEFAULT_COLORS = ["#2f6f5e", "#5b6cc2", "#c2665b", "#b58a1b", "#8a5bc2", "#3b8fb0"]


def current_admin() -> str | None:
    if time.time() < session.get("admin_until", 0):
        return session.get("admin_user")
    return None


def _start_admin_session(name: str):
    session["admin_user"] = name
    session["admin_until"] = time.time() + current_app.config["ADMIN_SESSION_MINUTES"] * 60


def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if pins.user_count() == 0:
            return redirect(url_for("admin.setup"))
        name = current_admin()
        if not name:
            return redirect(url_for("admin.unlock", next=request.path))
        _start_admin_session(name)  # sliding window
        return view(*args, **kwargs)
    return wrapper


@bp.route("/setup", methods=["GET", "POST"])
def setup():
    """First run only: create the first household member (no PIN exists yet)."""
    if pins.user_count() > 0:
        return redirect(url_for("admin.index"))
    form = {"name": "", "color": DEFAULT_COLORS[0]}
    if request.method == "POST":
        form = {"name": request.form.get("name", ""), "color": request.form.get("color", DEFAULT_COLORS[0])}
        try:
            pins.create_user(form["name"], form["color"], request.form.get("pin", ""), request.form.get("pin2", ""))
        except pins.PinError as exc:
            flash(str(exc), "crit")
        else:
            name = form["name"].strip()
            audit(name, "hub", "setup", "created first household member")
            _start_admin_session(name)
            flash(f"Welcome, {name}. Add the rest of the household below.", "ok")
            return redirect(url_for("admin.index"))
    return render_template("admin/setup.html", form=form)


@bp.route("/unlock", methods=["GET", "POST"])
def unlock():
    if pins.user_count() == 0:
        return redirect(url_for("admin.setup"))
    nxt = request.args.get("next", "")
    if not nxt.startswith("/admin") or nxt.startswith("//"):
        nxt = url_for("admin.index")
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        user, locked = pins.verify(str(body.get("pin", "")), request.remote_addr or "unknown")
        if locked:
            return jsonify(error=f"Too many attempts. Try again in {locked}s."), 429
        if not user:
            return jsonify(error="Incorrect PIN"), 401
        _start_admin_session(user["name"])
        return jsonify(ok=True, next=nxt)
    return render_template("admin/unlock.html", next=nxt)


@bp.post("/lock")
def lock():
    session.pop("admin_user", None)
    session.pop("admin_until", None)
    return redirect(url_for("views.dashboard"))


@bp.app_template_filter("filesize")
def filesize(n: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit in ("bytes", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def storage_rows(modules, info) -> list[dict]:
    """One row per disk (the hub's own, plus any other a module keeps its files on), each with the modules that report a size."""
    own = shutil.disk_usage(current_app.config["DATA_DIR"])
    disks = [{"name": "This server", "free": own.free, "total": own.total, "modules": []}]
    for m in modules:
        s = (info.get(m["id"]) or {}).get("storage")
        if not s:
            continue
        # The same disk reports the same size; free space drifts a little between the two readings.
        disk = next((d for d in disks if d["total"] == s["total"] and abs(d["free"] - s["free"]) < max(1e9, d["total"] * 0.01)), None)
        if not disk:
            disk = {"name": f"{m['manifest']['name']} drive", "free": s["free"], "total": s["total"], "modules": []}
            disks.append(disk)
        disk["modules"].append({"name": m["manifest"]["name"], "used": s["used"], "note": s["note"]})
    for d in disks:
        d["percent"] = round(100 * (d["total"] - d["free"]) / d["total"]) if d["total"] else 0
        d["state"] = "crit" if d["free"] < 2 * 1024 ** 3 else "warn" if d["free"] < 10 * 1024 ** 3 or d["percent"] >= 90 else ""
    return disks


@bp.get("/")
@admin_required
def index():
    cfg = current_app.config
    snap = registry.snapshot(cfg["MODULES_FILE"], cfg["REGISTRY_TTL_SECONDS"], cfg["MODULE_TIMEOUT_SECONDS"],
                             force=True)
    info = registry.admin_info(snap["modules"], cfg["MODULE_TIMEOUT_SECONDS"])
    log = get_db().execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT 50").fetchall()
    users = pins.list_users()
    next_color = DEFAULT_COLORS[len(users) % len(DEFAULT_COLORS)]
    return render_template("admin/index.html", modules=snap["modules"], users=users, log=log,
                           admin=current_admin(), next_color=next_color, disks=storage_rows(snap["modules"], info),
                           module_links=[link for m in snap["modules"] for link in (info.get(m["id"]) or {}).get("links", [])],
                           modules_file=str(cfg["MODULES_FILE"]))


@bp.post("/users")
@admin_required
def add_user():
    f = request.form
    try:
        pins.create_user(f.get("name", ""), f.get("color", ""), f.get("pin", ""), f.get("pin2", ""))
    except pins.PinError as exc:
        flash(str(exc), "crit")
    else:
        audit(current_admin(), "hub", "add member", f.get("name", "").strip())
        flash("Member added.", "ok")
    return redirect(url_for("admin.index") + "#members")


@bp.post("/users/<int:user_id>")
@admin_required
def edit_user(user_id):
    f = request.form
    try:
        pins.update_user(user_id, f.get("name", ""), f.get("color", ""), f.get("pin", ""), f.get("pin2", ""))
    except pins.PinError as exc:
        flash(str(exc), "crit")
    else:
        detail = f.get("name", "").strip() + (" (PIN changed)" if f.get("pin") else "")
        audit(current_admin(), "hub", "edit member", detail)
        flash("Member updated.", "ok")
    return redirect(url_for("admin.index") + "#members")


@bp.post("/users/<int:user_id>/delete")
@admin_required
def delete_user(user_id):
    row = get_db().execute("SELECT name FROM users WHERE id = ?", (user_id,)).fetchone()
    try:
        pins.delete_user(user_id)
    except pins.PinError as exc:
        flash(str(exc), "crit")
    else:
        audit(current_admin(), "hub", "delete member", row["name"] if row else str(user_id))
        flash("Member removed.", "ok")
    return redirect(url_for("admin.index") + "#members")
