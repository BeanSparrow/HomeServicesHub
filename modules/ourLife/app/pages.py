"""The rules: what a day is, when a page opens, when it locks, and who may see what.

- A day runs from DAY_STARTS (5 AM) to 5 AM, so a page written after midnight still belongs to the evening before.
- Sealed: today's pages can only be seen by whoever wrote them. They open for everyone when the next day starts.
  Pages for past days are open at once.
- Locked: a page can be changed for a week after it was first saved. The Admin page can reopen it for an hour.
"""
from __future__ import annotations

import random
import re
import sqlite3
from datetime import date, datetime, timedelta

LOCK_AFTER = timedelta(days=7)
REOPEN_FOR = timedelta(hours=1)
KEEP_REMOVED = timedelta(days=30)
MAX_TEXT, MAX_CAPTION, MAX_PHOTOS = 20_000, 200, 40


class PageError(ValueError):
    status = 400


class Locked(PageError):
    status = 423


class Changed(PageError):
    status = 409


class SomeoneElse(PageError):
    status = 403


HAS_CONTENT = "(p.text <> '' OR EXISTS (SELECT 1 FROM photos f WHERE f.page_id = p.id AND f.deleted_at IS NULL))"


def connect(path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def iso(when: datetime) -> str:
    return when.isoformat(timespec="seconds")


def today(now: datetime, day_starts: int) -> date:
    return (now - timedelta(hours=day_starts)).date()


def parse_day(value, latest: date) -> str:
    """A real date that isn't in the future."""
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        raise PageError("Pick a day.")
    try:
        day = date.fromisoformat(value)
    except ValueError:
        raise PageError("That day doesn't exist.") from None
    if day > latest:
        raise PageError("That day hasn't happened yet.")
    if day.year < 1900:
        raise PageError("That's a little too far back.")
    return day.isoformat()


# ---------- people ----------

def remember(db, person: dict) -> None:
    db.execute("INSERT INTO people (id, name, color) VALUES (?, ?, ?)"
               " ON CONFLICT (id) DO UPDATE SET name = excluded.name, color = excluded.color",
               (person["id"], person["name"], person["color"]))
    db.commit()


def people(db) -> list[dict]:
    return [dict(r) for r in db.execute("SELECT * FROM people ORDER BY id")]


# ---------- writing ----------

def locks_at(page) -> datetime | None:
    if not page or not page["saved_at"]:
        return None
    end = datetime.fromisoformat(page["saved_at"]) + LOCK_AFTER
    if page["reopened_until"]:
        end = max(end, datetime.fromisoformat(page["reopened_until"]))
    return end


def is_locked(page, now: datetime) -> bool:
    end = locks_at(page)
    return bool(end and now >= end)


def find(db, person_id: int, day: str):
    return db.execute("SELECT * FROM pages WHERE person_id = ? AND day = ?", (person_id, day)).fetchone()


def _open_page(db, person_id: int, day: str, now: datetime):
    """The person's page for that day, ready to change (created if needed)."""
    db.execute("INSERT OR IGNORE INTO pages (person_id, day, seed) VALUES (?, ?, ?)", (person_id, day, random.randint(1, 9999)))
    page = find(db, person_id, day)
    if is_locked(page, now):
        raise Locked("This page is locked. It can be reopened from the Admin page.")
    return page


def _touch(db, page_id: int, now: datetime) -> None:
    """Start the week when the first words or photo arrive; forget it if the page is emptied again."""
    filled = db.execute(f"SELECT 1 FROM pages p WHERE p.id = ? AND {HAS_CONTENT}", (page_id,)).fetchone()
    db.execute("UPDATE pages SET updated_at = ?, saved_at = CASE WHEN ? THEN COALESCE(saved_at, ?)"
               " WHEN reopened_until IS NULL THEN NULL ELSE saved_at END WHERE id = ?",
               (iso(now), bool(filled), iso(now), page_id))


def save_text(db, person_id: int, day: str, text, version, now: datetime) -> None:
    if not isinstance(text, str):
        raise PageError("Nothing to save.")
    if len(text) > MAX_TEXT:
        raise PageError(f"That's more than {MAX_TEXT:,} characters. Trim it a little to save.")
    page = _open_page(db, person_id, day, now)
    text = text.replace("\r\n", "\n").rstrip()
    if text != page["text"]:
        if version != page["version"]:
            raise Changed("This page was changed on another device.")
        db.execute("UPDATE pages SET text = ?, version = version + 1 WHERE id = ?", (text, page["id"]))
        _touch(db, page["id"], now)
    db.commit()


def shuffle(db, person_id: int, day: str, now: datetime) -> None:
    page = _open_page(db, person_id, day, now)
    db.execute("UPDATE pages SET seed = seed + 1 WHERE id = ?", (page["id"],))
    db.commit()


def check_room(db, person_id: int, day: str, now: datetime) -> None:
    """Before storing a file: is the page open, and is there room on it?"""
    page = _open_page(db, person_id, day, now)
    db.commit()
    if db.execute("SELECT COUNT(*) FROM photos WHERE page_id = ? AND deleted_at IS NULL", (page["id"],)).fetchone()[0] >= MAX_PHOTOS:
        raise PageError(f"A page holds {MAX_PHOTOS} photos.")


def add_photo(db, person_id: int, day: str, photo: dict, now: datetime) -> int:
    page = _open_page(db, person_id, day, now)
    row = {**photo, "page_id": page["id"], "added_at": iso(now)}
    cur = db.execute(f"INSERT INTO photos ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    _touch(db, page["id"], now)
    db.commit()
    return cur.lastrowid


def _my_photo(db, person_id: int, photo_id: int, now: datetime):
    row = db.execute("SELECT f.*, p.day, p.person_id FROM photos f JOIN pages p ON p.id = f.page_id WHERE f.id = ?", (photo_id,)).fetchone()
    if not row or row["person_id"] != person_id:
        raise LookupError
    _open_page(db, person_id, row["day"], now)
    return row


def set_caption(db, person_id: int, photo_id: int, caption, now: datetime) -> None:
    photo = _my_photo(db, person_id, photo_id, now)
    db.execute("UPDATE photos SET caption = ? WHERE id = ?", (" ".join(str(caption or "").split())[:MAX_CAPTION], photo["id"]))
    _touch(db, photo["page_id"], now)
    db.commit()


def show_photo(db, person_id: int, photo_id: int, shown: bool, now: datetime) -> str:
    """Take a photo off the page, or put it back. Returns the page's day."""
    photo = _my_photo(db, person_id, photo_id, now)
    db.execute("UPDATE photos SET deleted_at = ? WHERE id = ?", (None if shown else iso(now), photo["id"]))
    _touch(db, photo["page_id"], now)
    db.commit()
    return photo["day"]


def move_photos(db, person_id: int, ids, day: str, now: datetime) -> None:
    if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
        raise PageError("Nothing to move.")
    photos = [_my_photo(db, person_id, i, now) for i in ids]
    target = _open_page(db, person_id, day, now)
    for photo in photos:
        db.execute("UPDATE photos SET page_id = ? WHERE id = ?", (target["id"], photo["id"]))
    for page_id in {target["id"], *(p["page_id"] for p in photos)}:
        _touch(db, page_id, now)
    db.commit()


def purge_removed(db, now: datetime) -> list[str]:
    """Photos removed over 30 days ago: forget them and return their files."""
    old = db.execute("SELECT id, file FROM photos WHERE deleted_at < ?", (iso(now - KEEP_REMOVED),)).fetchall()
    for row in old:
        db.execute("UPDATE yearbooks SET cover_photo_id = NULL WHERE cover_photo_id = ?", (row["id"],))
        db.execute("DELETE FROM photos WHERE id = ?", (row["id"],))
    db.commit()
    return [row["file"] for row in old]


# ---------- the Admin page ----------

def locked_pages(db, now: datetime, day: str | None = None, limit: int = 30) -> list[dict]:
    rows = db.execute(f"""SELECT p.*, w.name, w.color FROM pages p JOIN people w ON w.id = p.person_id
                          WHERE {HAS_CONTENT} AND p.saved_at <= ? {'AND p.day = ?' if day else ''}
                          ORDER BY p.day DESC, w.id LIMIT ?""",
                      (iso(now - LOCK_AFTER), *([day] if day else []), limit)).fetchall()
    return [{**dict(r), "open": not is_locked(r, now)} for r in rows]


def reopen(db, page_id: int, now: datetime):
    page = db.execute("SELECT p.*, w.name FROM pages p JOIN people w ON w.id = p.person_id WHERE p.id = ?", (page_id,)).fetchone()
    if not page or not is_locked(page, now):
        raise PageError("That page isn't locked.")
    db.execute("UPDATE pages SET reopened_until = ? WHERE id = ?", (iso(now + REOPEN_FOR), page_id))
    db.commit()
    return page


# ---------- how a page looks ----------

def arrange(photos: list[dict], seed: int) -> list[dict]:
    """Rows of prints. Within a row, widths follow the photos' shapes, so heights match; the seed varies the rest."""
    rng = random.Random(seed)
    rows, row, total = [], [], 0.0

    def close():
        nonlocal row, total
        # Never taller than about 3/4 of the page's width: a single upright photo stays narrower than the page.
        width = min(100.0, 74 * total) * rng.uniform(0.92, 1.0)
        rows.append({"photos": row, "width": round(width, 1), "side": rng.choice(["start", "center", "end"])})
        row, total = [], 0.0

    target = rng.uniform(1.3, 2.9)
    for photo in photos:
        shape = max(0.4, min(2.8, photo["w"] / photo["h"]))
        row.append({**photo, "shape": round(shape, 3), "tilt": round(rng.uniform(-2.3, 2.3), 2),
                    "hold": rng.choice(["tape", "tape", "corners"]), "tape": rng.randint(-7, 7)})
        total += shape
        if total >= target:
            close()
            target = rng.uniform(1.3, 2.9)
    if row:
        close()
    return rows


def _photos(db, page_ids: list[int]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {i: [] for i in page_ids}
    for start in range(0, len(page_ids), 500):
        part = page_ids[start:start + 500]
        for r in db.execute(f"SELECT id, page_id, caption, w, h, taken FROM photos WHERE deleted_at IS NULL AND page_id IN ({','.join('?' * len(part))})"
                            " ORDER BY COALESCE(taken, added_at), id", part):
            out[r["page_id"]].append(dict(r))
    return out


def _dress(db, rows) -> list[dict]:
    photos = _photos(db, [r["id"] for r in rows])
    out = []
    for r in rows:
        written = datetime.fromisoformat(r["saved_at"]).date() if r["saved_at"] else None
        late = written and (written - date.fromisoformat(r["day"])).days > 1
        out.append({**dict(r), "photos": photos[r["id"]], "rows": arrange(photos[r["id"]], r["seed"]), "written": written.isoformat() if late else None})
    return out


def mine(db, person_id: int, day: str, now: datetime) -> dict:
    """A person's own page, for writing."""
    page = find(db, person_id, day)
    if not page:
        return {"day": day, "text": "", "version": 0, "photos": [], "rows": [], "saved_at": None, "locked": False, "locks_at": None}
    end = locks_at(page)
    return {**_dress(db, [page])[0], "locked": is_locked(page, now), "locks_at": iso(end) if end else None}


# ---------- looking back (open days only) ----------

def spreads(db, before: date, first: str = "0000", last: str = "9999", person: int | None = None, starred: bool = False) -> list[dict]:
    """Every open day in a range with its pages: [{day, starred, pages}], oldest first."""
    rows = db.execute(f"""SELECT p.*, w.name, w.color FROM pages p JOIN people w ON w.id = p.person_id
                          WHERE {HAS_CONTENT} AND p.day < ? AND p.day >= ? AND p.day <= ?
                          {'AND p.person_id = ?' if person else ''} {'AND p.day IN (SELECT day FROM stars)' if starred else ''}
                          ORDER BY p.day, w.id""", (before.isoformat(), first, last, *([person] if person else []))).fetchall()
    stars = {r["day"] for r in db.execute("SELECT day FROM stars")}
    days: dict[str, dict] = {}
    for page in _dress(db, rows):
        days.setdefault(page["day"], {"day": page["day"], "starred": page["day"] in stars, "pages": []})["pages"].append(page)
    return list(days.values())


def neighbours(db, before: date, day: str) -> tuple[str | None, str | None]:
    pick = lambda how, order: db.execute(f"SELECT p.day FROM pages p WHERE {HAS_CONTENT} AND p.day < ? AND p.day {how} ? ORDER BY p.day {order} LIMIT 1",
                                         (before.isoformat(), day)).fetchone()
    prev, nxt = pick("<", "DESC"), pick(">", "ASC")
    return prev and prev["day"], nxt and nxt["day"]


def day_marks(db, before: date, first: str, last: str) -> dict[str, dict]:
    """For the calendar: {day: {photo, colors, people, starred}}."""
    out: dict[str, dict] = {}
    for r in db.execute(f"""SELECT p.day, p.person_id, w.color, w.name, s.day IS NOT NULL AS starred,
                              (SELECT f.id FROM photos f WHERE f.page_id = p.id AND f.deleted_at IS NULL ORDER BY COALESCE(f.taken, f.added_at), f.id LIMIT 1) AS photo
                            FROM pages p JOIN people w ON w.id = p.person_id LEFT JOIN stars s ON s.day = p.day
                            WHERE {HAS_CONTENT} AND p.day < ? AND p.day BETWEEN ? AND ? ORDER BY p.day, w.id""",
                        (before.isoformat(), first, last)):
        mark = out.setdefault(r["day"], {"photo": None, "colors": [], "people": [], "names": [], "starred": bool(r["starred"])})
        mark["photo"] = mark["photo"] or r["photo"]
        mark["colors"].append(r["color"])
        mark["people"].append(r["person_id"])
        mark["names"].append(r["name"])
    return out


def years(db, before: date) -> list[dict]:
    """One volume per year that has an open page, newest first."""
    rows = db.execute(f"SELECT substr(p.day, 1, 4) AS year, COUNT(DISTINCT p.day) AS days FROM pages p WHERE {HAS_CONTENT} AND p.day < ?"
                      " GROUP BY 1 ORDER BY 1 DESC", (before.isoformat(),)).fetchall()
    return [{"year": int(r["year"]), "days": r["days"], "cover": cover_of(db, before, int(r["year"]))} for r in rows]


def cover_of(db, before: date, year: int) -> int | None:
    """The chosen cover, else a photo from a starred day, else the year's first photo."""
    row = db.execute("""SELECT f.id FROM photos f JOIN pages p ON p.id = f.page_id
                        LEFT JOIN yearbooks y ON y.cover_photo_id = f.id AND y.year = ? LEFT JOIN stars s ON s.day = p.day
                        WHERE f.deleted_at IS NULL AND p.day < ? AND substr(p.day, 1, 4) = ?
                        ORDER BY y.year IS NULL, s.day IS NULL, p.day, f.id LIMIT 1""", (year, before.isoformat(), str(year))).fetchone()
    return row and row["id"]


def on_this_day(db, before: date, day: date) -> list[dict]:
    """The same date in earlier years, most recent first."""
    days = db.execute(f"SELECT DISTINCT p.day FROM pages p WHERE {HAS_CONTENT} AND p.day < ? AND p.day < ? AND substr(p.day, 6) = ? ORDER BY p.day DESC",
                      (before.isoformat(), day.isoformat(), day.isoformat()[5:])).fetchall()
    return [spreads(db, before, r["day"], r["day"])[0] for r in days]


def search(db, before: date, words: str, person: int | None = None, year: int | None = None, limit: int = 200) -> list[dict]:
    """Pages whose text or captions contain every word."""
    terms = words.split()[:8]
    if not terms:
        return []
    like = lambda t: "%" + re.sub(r"([\\%_])", r"\\\1", t) + "%"
    where, args = [], []
    for t in terms:
        where.append("(p.text LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM photos f WHERE f.page_id = p.id AND f.deleted_at IS NULL AND f.caption LIKE ? ESCAPE '\\'))")
        args += [like(t), like(t)]
    if person:
        where.append("p.person_id = ?")
        args.append(person)
    if year:
        where.append("substr(p.day, 1, 4) = ?")
        args.append(str(year))
    rows = db.execute(f"""SELECT p.*, w.name, w.color FROM pages p JOIN people w ON w.id = p.person_id
                          WHERE p.day < ? AND {HAS_CONTENT} AND {' AND '.join(where)} ORDER BY p.day DESC, w.id LIMIT ?""",
                      (before.isoformat(), *args, limit)).fetchall()
    photos = _photos(db, [r["id"] for r in rows])
    spot = re.compile("(" + "|".join(re.escape(t) for t in terms) + ")", re.I)
    out = []
    for r in rows:
        caption = next((f for f in photos[r["id"]] if spot.search(f["caption"])), None)
        hit = spot.search(r["text"])
        source = r["text"] if hit or not caption else caption["caption"]
        start = max(0, (hit.start() if hit else 0) - 70)
        cut = " ".join(source[start:start + 220].split())
        pieces = [(bit, i % 2 == 1) for i, bit in enumerate(spot.split(("… " if start else "") + cut + (" …" if start + 220 < len(source) else ""))) if bit]
        out.append({"day": r["day"], "name": r["name"], "color": r["color"], "pieces": pieces,
                    "photo": caption["id"] if caption else (photos[r["id"]][0]["id"] if photos[r["id"]] else None)})
    return out


# ---------- the Yearbook ----------

def set_star(db, day: str, on: bool) -> None:
    db.execute("INSERT OR IGNORE INTO stars VALUES (?)" if on else "DELETE FROM stars WHERE day = ?", (day,))
    db.commit()


def set_cover(db, before: date, photo_id) -> int:
    row = db.execute("SELECT p.day FROM photos f JOIN pages p ON p.id = f.page_id WHERE f.id = ? AND f.deleted_at IS NULL AND p.day < ?",
                     (photo_id, before.isoformat())).fetchone()
    if not row:
        raise LookupError
    year = int(row["day"][:4])
    db.execute("INSERT INTO yearbooks VALUES (?, ?) ON CONFLICT (year) DO UPDATE SET cover_photo_id = excluded.cover_photo_id", (year, photo_id))
    db.commit()
    return year


def can_close(year: int, day: date) -> bool:
    """Closing notes can be written from December on."""
    return (year, 12) <= (day.year, day.month)


def closing_notes(db, year: int, day: date) -> list[dict]:
    """Both notes, once the year is over. Until then they are sealed, like a day."""
    if day.year <= year:
        return []
    return [dict(r) for r in db.execute("SELECT n.text, w.name, w.color, w.id FROM closing_notes n JOIN people w ON w.id = n.person_id WHERE year = ? ORDER BY w.id", (year,))]


def save_closing(db, year: int, person_id: int, text, day: date, now: datetime) -> None:
    if not can_close(year, day):
        raise PageError(f"The closing note for {year} opens in December.")
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise PageError("That note can't be saved.")
    if text.strip():
        db.execute("INSERT INTO closing_notes VALUES (?, ?, ?, ?) ON CONFLICT (year, person_id) DO UPDATE SET text = excluded.text, updated_at = excluded.updated_at",
                   (year, person_id, text.replace("\r\n", "\n").strip(), iso(now)))
    else:
        db.execute("DELETE FROM closing_notes WHERE year = ? AND person_id = ?", (year, person_id))
    db.commit()


# ---------- storage ----------

def storage(db, now: datetime) -> dict:
    """{bytes, photos, per_day}. per_day is None until there are two weeks to judge by."""
    total, count = db.execute("SELECT COALESCE(SUM(bytes), 0), COUNT(*) FROM photos").fetchone()
    first = db.execute("SELECT MIN(added_at) FROM photos").fetchone()[0]
    per_day = None
    if first:
        since = max(datetime.fromisoformat(first), now - timedelta(days=90))
        days = (now - since).total_seconds() / 86400
        if days >= 14:
            per_day = db.execute("SELECT COALESCE(SUM(bytes), 0) FROM photos WHERE added_at >= ?", (iso(since),)).fetchone()[0] / days
    return {"bytes": total, "photos": count, "per_day": per_day}
