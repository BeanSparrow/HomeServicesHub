"""WRITE: add a book, looking up its author, year, pages and cover in Open Library."""
from .. import books, covers, openlibrary
from . import ToolError
from ._find import brief

TOOL = {
    "description": "Add a book to the Reading Nook. Author, year, page count and cover are looked up from the title. "
                   "Dates may be a day (2026-12-25), a month (2026-12) or a year (2026).",
    "tier": "write",
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string", "maxLength": 300},
            "author": {"type": "string", "maxLength": 200, "description": "Helps find the right book."},
            "status": {"type": "string", "enum": list(books.STATUSES), "description": "Default 'want' (up next)."},
            "started": {"type": "string", "maxLength": 10},
            "finished": {"type": "string", "maxLength": 10, "description": "Sets status to finished."},
            "rating": {"type": "number", "minimum": 0.5, "maximum": 5, "description": "Half steps."},
            "review": {"type": "string", "maxLength": books.MAX_REVIEW},
        },
        "required": ["title"],
        "additionalProperties": False,
    },
}


def run(args, ctx):
    data = {k: v for k, v in args.items() if v is not None}
    note, match = None, None
    try:
        wanted = books.title_key(args["title"])
        match = next((b for b in openlibrary.search(f"{args['title']} {args.get('author') or ''}")
                      if books.title_key(b["title"]).startswith(wanted)), None)
        if not match:
            note = "Not found in Open Library, added as given with a drawn cover."
    except openlibrary.LookupFailed as exc:
        note = str(exc)
    if match:
        data = {**{k: match[k] for k in ("title", "author", "published", "pages", "ol_key")}, **data, "title": match["title"]}
    try:
        book = books.add(ctx.conn, data)
    except books.BookError as exc:
        raise ToolError(str(exc)) from exc
    if match and match["cover_id"]:
        folder = ctx.app.config["COVERS_DIR"]
        try:
            book = books.set_cover(ctx.conn, book["id"], covers.save(openlibrary.fetch_cover(match["cover_id"]), folder), folder)
        except (openlibrary.LookupFailed, covers.CoverError) as exc:
            note = str(exc)
    return {"added": brief(book), **({"note": note} if note else {})}
