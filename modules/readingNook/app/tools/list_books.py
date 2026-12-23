"""READ: the collection, filtered."""
from .. import books
from ._find import brief

TOOL = {
    "description": "List books in the Reading Nook with status, reading dates, star rating (0.5-5) and review, plus totals. "
                   "'finished' = read, 'reading' = now, 'want' = up next.",
    "tier": "read",
    "input_schema": {
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": list(books.STATUSES), "description": "Default: all."},
            "search": {"type": "string", "maxLength": 200, "description": "Text in the title or author."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 500, "description": "Default 100, latest read first."},
        },
        "additionalProperties": False,
    },
}


def run(args, ctx):
    found = books.all_books(ctx.conn)
    if args.get("status"):
        found = [b for b in found if b["status"] == args["status"]]
    if args.get("search"):
        q = args["search"].lower()
        found = [b for b in found if q in f"{b['title']} {b['author']}".lower()]
    found.sort(key=lambda b: (b["finished"] or "", b["started"] or "", b["id"]), reverse=True)
    return {"totals": books.totals(ctx.conn), "matches": len(found), "books": [brief(b) for b in found[:args.get("limit") or 100]]}
