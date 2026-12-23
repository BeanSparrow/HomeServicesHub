"""WRITE: change reading status, dates, rating or review."""
from .. import books
from . import ToolError
from ._find import brief, find_book

TOOL = {
    "description": "Update a book in the Reading Nook: status, dates, star rating or review. Setting 'finished' marks it read. "
                   "'review' replaces the existing review, so read it first with list_books.",
    "tier": "write",
    "input_schema": {
        "type": "object",
        "properties": {
            "book": {"type": "string", "maxLength": 300, "description": "Title or id."},
            "status": {"type": "string", "enum": list(books.STATUSES)},
            "started": {"type": "string", "maxLength": 10, "description": "2026-12-25, 2026-12 or 2026."},
            "finished": {"type": "string", "maxLength": 10, "description": "2026-12-25, 2026-12 or 2026."},
            "rating": {"type": "number", "minimum": 0.5, "maximum": 5, "description": "Half steps."},
            "review": {"type": "string", "maxLength": books.MAX_REVIEW},
        },
        "required": ["book"],
        "additionalProperties": False,
    },
}


def run(args, ctx):
    book = find_book(ctx.conn, args["book"])
    changes = {k: v for k, v in args.items() if k != "book" and v is not None}
    if not changes:
        raise ToolError("Nothing to change: give a status, date, rating or review.")
    try:
        return {"updated": brief(books.update(ctx.conn, book["id"], changes))}
    except books.BookError as exc:
        raise ToolError(str(exc)) from exc
