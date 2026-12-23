"""The sort pile: books found on an e-reader, sorted one tap at a time."""
from __future__ import annotations

from . import books, covers

ANSWERS = ("finished", "reading", "want", "skip")
LOOK = ("cover", "spine", "ink", "accent")
SHOWN = ("id", "title", "author", "published", "pages", *LOOK, "loaded", "opened")


def waiting(db) -> list[dict]:
    """Most recently loaded first: those are the easiest to remember."""
    rows = db.execute("SELECT * FROM sort_pile WHERE answer IS NULL ORDER BY loaded DESC, id")
    return [{k: r[k] for k in SHOWN} for r in rows]


def count(db) -> int:
    return db.execute("SELECT COUNT(*) FROM sort_pile WHERE answer IS NULL").fetchone()[0]


def put(db, item: dict, look: dict | None = None) -> bool:
    """Add one book to the pile. False if it is already in the pile or in the nook."""
    fields = books.clean({k: item.get(k) for k in ("title", "author", "published", "pages")})
    dates = {k: books.parse_date(item.get(k), k.capitalize()) for k in ("loaded", "opened")}
    if books.find_same(db, fields["title"], fields["author"], item.get("ol_key")):
        return False
    key = item.get("ol_key")
    if key and db.execute("SELECT 1 FROM sort_pile WHERE ol_key = ?", (key,)).fetchone():
        key = None          # two volumes matched one catalog entry: keep them as two books
    row = {**fields, **dates, "ol_key": key,
           **(look or {"cover": None, **covers.cloth(fields["title"], fields["author"])})}
    cur = db.execute(f"INSERT OR IGNORE INTO sort_pile ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
    db.commit()
    return cur.rowcount > 0


def _row(db, item_id: int):
    return db.execute("SELECT * FROM sort_pile WHERE id = ?", (item_id,)).fetchone()


def answer(db, item_id: int, data: dict, folder) -> dict | None:
    """Returns {book, already}: the book on the shelf (None if skipped), and whether it was there before."""
    row = _row(db, item_id)
    if not row:
        return None
    choice = data.get("answer")
    if choice not in ANSWERS:
        raise books.BookError("Pick where the book goes.")
    if row["answer"]:
        raise books.BookError("That one is already sorted.")
    book, made = None, False
    if choice != "skip":
        new = {k: row[k] for k in ("title", "author", "published", "pages", "ol_key")}
        if choice == "finished":
            new.update(finished=data.get("finished"), rating=data.get("rating"))
        try:
            book, made = books.add(db, {**new, "status": choice}), True
            book = books.set_cover(db, book["id"], {k: row[k] for k in LOOK}, folder)
            if choice == "want":
                book = books.mark(db, book["id"], "ready_at")      # it came from the e-reader, so it's on there
        except books.Duplicate as same:
            book = same.book
    db.execute("UPDATE sort_pile SET answer = ?, book_id = ?, made_book = ? WHERE id = ?",
               (choice, book["id"] if book else None, int(made), item_id))
    db.commit()
    return {"book": book, "already": bool(book and not made)}


def undo(db, item_id: int) -> dict | None:
    row = _row(db, item_id)
    if not row:
        return None
    if row["made_book"]:
        books.remove(db, row["book_id"])
    db.execute("UPDATE sort_pile SET answer = NULL, book_id = NULL, made_book = 0 WHERE id = ?", (item_id,))
    db.commit()
    return {k: row[k] for k in SHOWN}
