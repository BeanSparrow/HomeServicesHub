"""Pages and JSON API. Everything except sign-in needs a household PIN, entered once per device."""
from __future__ import annotations

import calendar
import time
from datetime import date, timedelta
from functools import wraps

import requests
from flask import Blueprint, Response, abort, current_app, g, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from . import export, get_db, now, pages, pictures, today

bp = Blueprint("life", __name__)

VISIT_MINUTES = 30                       # sign-in on a device that isn't remembered
CLOTH = ["#2f55a4", "#a33b32", "#2e6a50", "#6a3f86", "#a5631a", "#1f6476", "#8c2f5c", "#4c5a2b"]
PROMPTS = ["What do you want to remember about today?", "What made you laugh?", "What was the best five minutes?", "Who did you see?",
           "What did today sound like?", "What went sideways?", "What did you eat that was worth it?", "What would you have missed if you'd stayed in bed?",
           "What's a small thing that went right?", "What are you two like these days?"]


# ---------- who is this ----------

def me():
    if "me" not in g:
        g.me = None
        if session.get("person") and (session.permanent or time.time() < session.get("until", 0)):
            row = get_db().execute("SELECT * FROM people WHERE id = ?", (session["person"],)).fetchone()
            g.me = dict(row) if row else None
    return g.me


def signed_in(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not me():
            if request.path.startswith("/api/") or request.path.startswith("/photo/"):
                return jsonify(error="Enter your PIN to continue."), 401
            return redirect(url_for("life.hello", next=request.full_path.rstrip("?")))
        if not session.permanent:
            session["until"] = time.time() + VISIT_MINUTES * 60
        return view(*args, **kwargs)
    return wrapper


def hub_pin(pin: str):
    """(person, None) or (None, (message, status))."""
    try:
        r = requests.post(f"{current_app.config['HUB_URL']}/api/internal/pin/verify",
                          json={"pin": pin, "client": request.remote_addr, "module": "life"}, timeout=5)
        body = r.json()
    except (requests.RequestException, ValueError):
        return None, ("The hub isn't answering, so the PIN can't be checked.", 503)
    if r.status_code == 200:
        return body["user"], None
    return None, (body.get("error", "PIN rejected"), r.status_code if r.status_code in (401, 429) else 502)


def hub_audit(user: str, action: str, detail: str):
    try:
        requests.post(f"{current_app.config['HUB_URL']}/api/internal/audit", json={"user": user, "module": "life", "action": action, "detail": detail}, timeout=3)
    except requests.RequestException:
        current_app.logger.warning("audit log failed for %s", action)


@bp.get("/hello")
def hello():
    nxt = request.args.get("next", "")
    # Only paths inside this module: "/day/...", never "//elsewhere" or "/\\elsewhere".
    inside = nxt.startswith("/") and nxt[1:2] not in ("/", "\\") and "\\" not in nxt
    return render_template("hello.html", next=url_for("life.home").rstrip("/") + (nxt if inside else "/"))


@bp.post("/api/hello")
def sign_in():
    body = request.get_json(silent=True) or {}
    person, err = hub_pin(str(body.get("pin", "")))
    if err:
        return jsonify(error=err[0]), err[1]
    pages.remember(get_db(), person)
    session.clear()
    session["person"] = person["id"]
    session.permanent = bool(body.get("remember"))
    session["until"] = time.time() + VISIT_MINUTES * 60
    return jsonify(id=person["id"], name=person["name"])


@bp.post("/api/bye")
def sign_out():
    session.clear()
    return jsonify(ok=True)


# ---------- helpers ----------

@bp.app_errorhandler(pages.PageError)
def page_error(exc):
    return jsonify(error=str(exc)), exc.status


@bp.app_errorhandler(pictures.PhotoError)
def photo_error(exc):
    return jsonify(error=str(exc)), 400


@bp.app_errorhandler(LookupError)
def not_there(exc):
    if type(exc) is not LookupError:             # a KeyError or IndexError is a bug, not a missing page
        raise exc
    return jsonify(error="That's not there any more."), 404


@bp.app_errorhandler(413)
def too_big(_exc):
    return jsonify(error="That photo is too large (80 MB at most)."), 413


@bp.after_request
def keep_private(response):
    if "Cache-Control" not in response.headers or response.cache_control.no_cache:
        response.headers["Cache-Control"] = "no-store"        # a shared tablet shouldn't show pages after signing out
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _body() -> dict:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _writer(claimed) -> dict:
    """The signed-in person, if the page on screen is really theirs (someone may have signed in in another tab)."""
    if str(claimed) != str(me()["id"]):
        raise pages.SomeoneElse("Someone else is signed in on this device now. Reload to continue.")
    return me()


def _long(day, year=True) -> str:
    d = day if isinstance(day, date) else date.fromisoformat(day)
    return f"{d:%A, %B} {d.day}" + (f", {d.year}" if year else "")


@bp.app_context_processor
def helpers():
    return {"long_day": _long, "me": me(), "cloth": lambda year: CLOTH[year % len(CLOTH)], "month_name": lambda m: calendar.month_name[m]}


def _year(value: int) -> int:
    if not 1900 <= value <= today().year:
        abort(404)
    return value


# ---------- home ----------

@bp.get("/")
@signed_in
def home():
    db, day = get_db(), today()
    latest, _ = pages.neighbours(db, day, day.isoformat())
    return render_template("home.html", today=day, begun=bool(pages.mine(db, me()["id"], day.isoformat(), now())["saved_at"]), latest=latest, fresh=latest == (day - timedelta(days=1)).isoformat(),
                           years=pages.years(db, day), memories=pages.on_this_day(db, day, day))


# ---------- writing: only ever shows your own page ----------

@bp.get("/write")
@signed_in
def write():
    day = today()
    try:
        chosen = pages.parse_day(request.args.get("day") or day.isoformat(), day)
    except pages.PageError:
        return redirect(url_for("life.write"))
    page = pages.mine(get_db(), me()["id"], chosen, now())
    prompt = PROMPTS[date.fromisoformat(chosen).toordinal() % len(PROMPTS)]
    return render_template("write.html", page=page, day=chosen, today=day, is_today=chosen == day.isoformat(), prompt=prompt, state=_state(page))


def _state(page: dict) -> dict:
    return {**{k: page[k] for k in ("day", "text", "version", "saved_at", "locks_at", "locked")}, "photos": len(page["photos"]), "who": me()["id"]}


def _fresh(day: str, **extra):
    page = pages.mine(get_db(), me()["id"], day, now())
    return jsonify(page=_state(page), html=render_template("_prints.html", rows=page["rows"], edit=True), **extra)


@bp.patch("/api/pages/<day>")
@signed_in
def save_page(day):
    body, day = _body(), pages.parse_day(day, today())
    person = _writer(body.get("who"))
    if body.get("shuffle"):
        pages.shuffle(get_db(), person["id"], day, now())
        return _fresh(day)
    pages.save_text(get_db(), person["id"], day, body.get("text"), body.get("version"), now())
    return jsonify(page=_state(pages.mine(get_db(), person["id"], day, now())))


@bp.post("/api/pages/<day>/photos")
@signed_in
def upload(day):
    db, day, folder = get_db(), pages.parse_day(day, today()), current_app.config["PHOTOS_DIR"]
    person = _writer(request.form.get("who"))
    file = request.files.get("photo")
    if not file:
        raise pages.PageError("No photo arrived.")
    pages.check_room(db, person["id"], day, now())
    photo = pictures.store(file.stream, folder, now())
    try:
        photo_id = pages.add_photo(db, person["id"], day, photo, now())
    except Exception:
        pictures.erase(photo["file"], folder)
        raise
    for old in pages.purge_removed(db, now()):
        pictures.erase(old, folder)
    taken = photo["taken"] and pages.today(pages.datetime.fromisoformat(photo["taken"]), current_app.config["DAY_STARTS"])
    ok = taken and date(1900, 1, 1) <= taken <= today()
    return _fresh(day, id=photo_id, taken=taken.isoformat() if ok else None, taken_text=_long(taken) if ok else None)


@bp.patch("/api/photos/<int:photo_id>")
@signed_in
def edit_photo(photo_id):
    body = _body()
    person = _writer(body.get("who"))
    if "shown" in body:
        return _fresh(pages.show_photo(get_db(), person["id"], photo_id, bool(body["shown"]), now()))
    pages.set_caption(get_db(), person["id"], photo_id, body.get("caption"), now())
    return jsonify(ok=True)


@bp.post("/api/photos/move")
@signed_in
def move():
    body = _body()
    person = _writer(body.get("who"))
    day = pages.parse_day(body.get("day"), today())
    pages.move_photos(get_db(), person["id"], body.get("ids"), day, now())
    return jsonify(ok=True, day=day)


# ---------- photos ----------

@bp.get("/photo/<int:photo_id>/<any(page, tile, original):size>")
@signed_in
def photo(photo_id, size):
    row = get_db().execute("SELECT f.file, f.kind, f.deleted_at, p.day, p.person_id FROM photos f JOIN pages p ON p.id = f.page_id WHERE f.id = ?", (photo_id,)).fetchone()
    if not row or row["deleted_at"] or (row["day"] >= today().isoformat() and row["person_id"] != me()["id"]):
        abort(404)
    kind = pictures.KINDS[row["kind"]]
    response = send_from_directory(current_app.config["PHOTOS_DIR"], pictures.path_of(row["file"], size), mimetype=kind[1] if size == "original" else "image/jpeg",
                                   as_attachment=size == "original", download_name=f"{row['day']}-{photo_id}.{kind[0]}" if size == "original" else None)
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


# ---------- looking back ----------

@bp.get("/day/<day>")
@signed_in
def show_day(day):
    db, open_before = get_db(), today()
    try:
        day = pages.parse_day(day, open_before)
    except pages.PageError:
        abort(404)
    sealed = day >= open_before.isoformat()
    spread = None if sealed else next(iter(pages.spreads(db, open_before, day, day)), None)
    before, after = pages.neighbours(db, open_before, day)
    return render_template("day.html", day=day, sealed=sealed, spread=spread, before=before, after=after)


@bp.put("/api/days/<day>/star")
@signed_in
def star(day):
    day = pages.parse_day(day, today() - timedelta(days=1))
    pages.set_star(get_db(), day, bool(_body().get("on")))
    return jsonify(ok=True)


@bp.get("/year/<int:year>")
@signed_in
def show_year(year):
    db, day = get_db(), today()
    _year(year)
    marks = pages.day_marks(db, day, f"{year}-01-01", f"{year}-12-31")
    months = []
    for m in range(1, 13 if year < day.year else day.month + 1):
        first_weekday, length = calendar.monthrange(year, m)
        days = [f"{year}-{m:02d}-{d:02d}" for d in range(1, length + 1)]
        months.append({"n": m, "name": calendar.month_name[m], "blanks": (first_weekday + 1) % 7, "days": days, "filled": sum(d in marks for d in days)})
    photos = db.execute("SELECT COUNT(*) FROM photos f JOIN pages p ON p.id = f.page_id WHERE f.deleted_at IS NULL AND p.day < ? AND substr(p.day, 1, 4) = ?",
                        (day.isoformat(), str(year))).fetchone()[0]
    return render_template("year.html", year=year, months=months, marks=marks, today=day.isoformat(), photos=photos, cover=pages.cover_of(db, day, year),
                           stars=sum(m["starred"] for m in marks.values()), people=pages.people(db), over=day.year > year, can_close=pages.can_close(year, day),
                           notes=pages.closing_notes(db, year, day), years=[y["year"] for y in pages.years(db, day)])


@bp.get("/year/<int:year>/story")
@signed_in
def story(year):
    """A stretch of days to scroll through: a month, or the starred days, and optionally one person's pages."""
    db, day = get_db(), today()
    _year(year)
    month, person, starred = request.args.get("month", type=int), request.args.get("who", type=int), "starred" in request.args
    if month is not None and not 1 <= month <= 12:
        abort(404)
    if not month and not starred:
        return redirect(url_for("life.show_year", year=year))
    first, last = (f"{year}-{month:02d}-01", f"{year}-{month:02d}-31") if month else (f"{year}-01-01", f"{year}-12-31")
    found = pages.spreads(db, day, first, last, person, starred)
    others = sorted({int(d[5:7]) for d in pages.day_marks(db, day, f"{year}-01-01", f"{year}-12-31")}) if month else []
    return render_template("story.html", year=year, month=month, starred=starred, person=person, people=pages.people(db), spreads=found,
                           before=max((m for m in others if m < month), default=None) if month else None,
                           after=min((m for m in others if m > month), default=None) if month else None)


@bp.get("/search")
@signed_in
def search():
    words, person, year = request.args.get("q", "").strip()[:200], request.args.get("who", type=int), request.args.get("year", type=int)
    db, day = get_db(), today()
    return render_template("search.html", q=words, person=person, year=year, found=pages.search(db, day, words, person, year), people=pages.people(db),
                           years=[y["year"] for y in pages.years(db, day)])


@bp.put("/api/cover")
@signed_in
def cover():
    return jsonify(year=pages.set_cover(get_db(), today(), _body().get("photo")))


@bp.get("/year/<int:year>/closing")
@signed_in
def closing(year):
    if not pages.can_close(_year(year), today()):
        return redirect(url_for("life.show_year", year=year))
    row = get_db().execute("SELECT text FROM closing_notes WHERE year = ? AND person_id = ?", (year, me()["id"])).fetchone()
    return render_template("closing.html", year=year, text=row["text"] if row else "", over=today().year > year)


@bp.put("/api/years/<int:year>/closing")
@signed_in
def save_closing(year):
    body = _body()
    pages.save_closing(get_db(), _year(year), _writer(body.get("who"))["id"], body.get("text"), today(), now())
    return jsonify(ok=True)


@bp.get("/year/<int:year>/download")
@signed_in
def download(year):
    cfg = current_app.config
    return Response(export.year_zip(cfg["DB_PATH"], cfg["PHOTOS_DIR"], _year(year), today()), mimetype="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="our-life-{year}.zip"'})


# ---------- admin ----------

@bp.get("/admin")
@signed_in
def admin():
    day = request.args.get("day") or None
    if day:
        try:
            day = pages.parse_day(day, today())
        except pages.PageError:
            day = None
    return render_template("admin.html", locked=pages.locked_pages(get_db(), now(), day), day=day, today=today().isoformat())


@bp.post("/api/reopen")
@signed_in
def reopen():
    body = _body()
    person, err = hub_pin(str(body.get("pin", "")))
    if err:
        return jsonify(error=err[0]), err[1]
    page = pages.reopen(get_db(), body.get("page"), now())
    hub_audit(person["name"], "reopen page", f"{page['name']}'s page for {page['day']}, for one hour")
    return jsonify(ok=True)
