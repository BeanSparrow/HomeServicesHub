"""Shared by the tools: find one book by id or by title."""
from .. import books
from . import ToolError


def find_book(db, wanted: str) -> dict:
    wanted = wanted.strip()
    shelf = books.all_books(db)
    if wanted.isdigit():
        hit = [b for b in shelf if b["id"] == int(wanted)]
        if hit:
            return hit[0]
    key = books.title_key(wanted)
    hits = [b for b in shelf if b["title_key"] == key] or [b for b in shelf if key and key in b["title_key"]]
    if not hits:
        raise ToolError(f"No book matching '{wanted}' in the nook.", 404)
    if len(hits) > 1:
        raise ToolError("Several books match: " + "; ".join(f"{b['id']}: {b['title']} ({b['author']})" for b in hits[:8])
                        + ". Use the id.")
    return hits[0]


def brief(book: dict) -> dict:
    return {k: book[k] for k in ("id", "title", "author", "published", "pages", "status",
                                 "started", "finished", "rating", "review", "requested_at", "ready_at")}
