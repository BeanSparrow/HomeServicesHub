"""The book collection: validation, reading-status rules, sort keys and totals."""
from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta

from . import covers

STATUSES = ("want", "reading", "finished")
DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$")
MAX_REVIEW = 20000
EDITABLE = ("title", "author", "published", "pages", "status", "started", "finished", "rating", "review")
_PARTICLES = {"de", "da", "di", "du", "del", "der", "den", "la", "le", "van", "von", "st.", "st"}
_SUFFIXES = {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv", "phd", "ph.d.", "md", "m.d."}


class BookError(ValueError):
    """Invalid input. The message is shown to the reader."""


class Duplicate(BookError):
    def __init__(self, book: dict):
        super().__init__(f"“{book['title']}” is already in the nook.")
        self.book = book


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------- validation ----------

def _text(value, label: str, limit: int, required: bool = False) -> str:
    value = "" if value is None else value
    if not isinstance(value, str):
        raise BookError(f"{label} must be text.")
    value = " ".join(value.split())
    if required and not value:
        raise BookError(f"{label} can't be empty.")
    if len(value) > limit:
        raise BookError(f"{label} is too long.")
    return value


def _number(value, label: str, low: int, high: int) -> int | None:
    if value is None or value == "":
        return None
    try:
        n = int(str(value).strip())
    except ValueError:
        raise BookError(f"{label} must be a number.") from None
    if not low <= n <= high:
        raise BookError(f"{label} should be between {low} and {high}.")
    return n


def parse_date(value, label: str) -> str | None:
    """Accepts a day, a month or just a year, because old reads are half-remembered."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise BookError(f"{label} should be a date like 2026-12-25, or just a year.")
    try:
        first_day = date.fromisoformat((value + "-01-01")[:10])
    except ValueError:
        raise BookError(f"{label} isn't a real date.") from None
    if first_day.year < 1900:
        raise BookError(f"{label} is too long ago.")
    if first_day > date.today() + timedelta(days=1):  # a day of slack for timezone differences
        raise BookError(f"{label} is in the future.")
    return value


def _rating(value) -> float | None:
    if value is None or value == "" or value == 0:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.5 <= value <= 5 or value * 2 != int(value * 2):
        raise BookError("Rating goes from half a star to 5 stars.")
    return float(value)


def clean(changes: dict) -> dict:
    out = {}
    for key, value in changes.items():
        if key == "title":
            out[key] = _text(value, "Title", 300, required=True)
        elif key == "author":
            out[key] = _text(value, "Author", 200)
        elif key == "published":
            out[key] = _number(value, "Year published", 1, date.today().year + 5)
        elif key == "pages":
            out[key] = _number(value, "Pages", 1, 20000)
        elif key in ("started", "finished"):
            out[key] = parse_date(value, key.capitalize())
        elif key == "rating":
            out[key] = _rating(value)
        elif key == "review":
            if value is not None and not isinstance(value, str):
                raise BookError("Review must be text.")
            out[key] = (value or "").replace("\r\n", "\n").strip()
            if len(out[key]) > MAX_REVIEW:
                raise BookError("That review is too long to save.")
        elif key == "status":
            if value not in STATUSES:
                raise BookError(f"Status must be one of {', '.join(STATUSES)}.")
            out[key] = value
    return out


def _settle(book: dict, changes: dict) -> dict:
    """Keep status and dates in step: stamping a date moves the book to where it belongs."""
    merged = {**book, **changes}
    if "status" not in changes:
        if changes.get("finished"):
            merged["status"] = "finished"
        elif changes.get("started") and merged["status"] == "want":
            merged["status"] = "reading"
        elif "finished" in changes and book.get("finished") and merged["status"] == "finished":
            merged["status"] = "reading" if merged.get("started") else "want"
        elif "started" in changes and not changes["started"] and merged["status"] == "reading":
            merged["status"] = "want"
    if merged["status"] != "finished":
        merged["finished"] = None
    if merged["status"] == "want":
        merged["started"] = None
    start, end = merged.get("started"), merged.get("finished")
    if start and end:
        n = min(len(start), len(end))            # compare only as exactly as both are known
        if end[:n] < start[:n]:
            raise BookError("Finished can't be before started.")
    return merged


# ---------- sort keys ----------

def title_key(title: str) -> str:
    return re.sub(r"^(the|a|an)\s+", "", title.strip().lower()).lstrip("\"'“‘([¡¿.… ")


def author_key(author: str) -> str:
    """'Ursula K. Le Guin' -> 'le guin, ursula k.' (first author only)."""
    words = author.split(",")[0].lower().split()
    while len(words) > 1 and words[-1] in _SUFFIXES:
        words.pop()
    if len(words) < 2:
        return " ".join(words)
    cut = len(words) - 1
    while cut > 1 and words[cut - 1] in _PARTICLES:
        cut -= 1
    return " ".join(words[cut:]) + ", " + " ".join(words[:cut])


def to_dict(row) -> dict:
    book = {k: row[k] for k in row.keys() if k != "deleted_at"}
    book["title_key"] = title_key(book["title"])
    book["author_key"] = author_key(book["author"])
    return book


# ---------- collection ----------

def all_books(db) -> list[dict]:
    return [to_dict(r) for r in db.execute("SELECT * FROM books WHERE deleted_at IS NULL ORDER BY id")]


def get(db, book_id: int) -> dict | None:
    row = db.execute("SELECT * FROM books WHERE id = ? AND deleted_at IS NULL", (book_id,)).fetchone()
    return to_dict(row) if row else None


def find_same(db, title: str, author: str, ol_key: str | None = None) -> dict | None:
    if ol_key:
        row = db.execute("SELECT * FROM books WHERE ol_key = ? AND deleted_at IS NULL", (ol_key,)).fetchone()
        if row:
            return to_dict(row)
    row = db.execute("SELECT * FROM books WHERE lower(title) = lower(?) AND lower(author) = lower(?) AND deleted_at IS NULL",
                     (title, author)).fetchone()
    return to_dict(row) if row else None


def add(db, data: dict) -> dict:
    fields = clean({"title": None, **{k: data[k] for k in EDITABLE if k in data}})
    blank = {"author": "", "published": None, "pages": None, "status": "want",
             "started": None, "finished": None, "rating": None, "review": ""}
    book = _settle(blank, fields)
    ol_key = data.get("ol_key") or None
    if ol_key is not None and not re.match(r"^OL\d{1,12}W$", str(ol_key)):
        raise BookError("Unknown catalog id.")
    same = find_same(db, book["title"], book["author"], ol_key)
    if same:
        raise Duplicate(same)
    book.update(ol_key=ol_key, added_at=now_iso(), updated_at=now_iso(), **covers.cloth(book["title"], book["author"]))
    cols = list(book)
    cur = db.execute(f"INSERT INTO books ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [book[c] for c in cols])
    db.commit()
    return get(db, cur.lastrowid)


def update(db, book_id: int, data: dict) -> dict | None:
    book = get(db, book_id)
    if not book:
        return None
    changes = clean({k: data[k] for k in EDITABLE if k in data})
    if changes:
        merged = _settle(book, changes)
        db.execute(f"UPDATE books SET {', '.join(f'{k} = ?' for k in EDITABLE)}, updated_at = ? WHERE id = ?",
                   [merged[k] for k in EDITABLE] + [now_iso(), book_id])
        db.commit()
    return get(db, book_id)


def set_cover(db, book_id: int, look: dict | None, folder) -> dict | None:
    """look = covers.save() result, or None to go back to the drawn cover."""
    book = get(db, book_id)
    if not book:
        return None
    look = look or {"cover": None, **covers.cloth(book["title"], book["author"])}
    db.execute("UPDATE books SET cover = ?, spine = ?, ink = ?, accent = ?, updated_at = ? WHERE id = ?",
               (look["cover"], look["spine"], look["ink"], look["accent"], now_iso(), book_id))
    db.commit()
    old = book["cover"]
    if old and old != look["cover"] and not db.execute(
            "SELECT 1 FROM books WHERE cover = ? UNION SELECT 1 FROM sort_pile WHERE cover = ?", (old, old)).fetchone():
        (folder / old).unlink(missing_ok=True)
    return get(db, book_id)


def remove(db, book_id: int) -> bool:
    cur = db.execute("UPDATE books SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL", (now_iso(), book_id))
    db.commit()
    return cur.rowcount > 0


def restore(db, book_id: int) -> dict | None:
    db.execute("UPDATE books SET deleted_at = NULL WHERE id = ?", (book_id,))
    db.commit()
    return get(db, book_id)


def mark(db, book_id: int, column: str) -> dict | None:
    """Stamp requested_at or ready_at with the current time."""
    assert column in ("requested_at", "ready_at")
    # A new request starts over: it isn't on the e-reader yet.
    also = ", ready_at = NULL" if column == "requested_at" else ""
    db.execute(f"UPDATE books SET {column} = ?{also}, updated_at = ? WHERE id = ?", (now_iso(), now_iso(), book_id))
    db.commit()
    return get(db, book_id)


def open_requests(db) -> list[dict]:
    return [b for b in all_books(db) if b["status"] == "want" and b["requested_at"] and not b["ready_at"]]


def totals(db) -> dict:
    year = str(date.today().year)
    row = db.execute(
        "SELECT COUNT(*) AS books, COALESCE(SUM(pages), 0) AS pages,"
        " COALESCE(SUM(substr(finished, 1, 4) = ?), 0) AS this_year"
        " FROM books WHERE status = 'finished' AND deleted_at IS NULL", (year,)).fetchone()
    return dict(row)


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn
