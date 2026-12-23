"""The page and its JSON API."""
from __future__ import annotations

from flask import Blueprint, current_app, jsonify, render_template, request, send_from_directory, url_for

from . import books, covers, notify, openlibrary, sorting, suggestions

bp = Blueprint("nook", __name__)


def _db():
    from . import get_db
    return get_db()


def _body() -> dict:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise books.BookError("Expected a JSON object.")
    return body


def _found(book):
    return jsonify(book) if book else (jsonify(error="That book isn't in the nook any more."), 404)


@bp.app_errorhandler(books.BookError)
@bp.app_errorhandler(covers.CoverError)
def bad_input(exc):
    if isinstance(exc, books.Duplicate):
        return jsonify(error=str(exc), book=exc.book), 409
    return jsonify(error=str(exc)), 400


@bp.app_errorhandler(openlibrary.LookupFailed)
def lookup_failed(exc):
    return jsonify(error=str(exc)), 502


@bp.app_errorhandler(notify.NotifyError)
def not_sent(exc):
    return jsonify(error=str(exc)), exc.status


@bp.app_errorhandler(413)
def too_large(_exc):
    return jsonify(error="That picture is too large (12 MB at most)."), 413


@bp.get("/")
def index():
    return render_template("index.html", books=books.all_books(_db()), to_sort=sorting.count(_db()))


@bp.get("/next")
def next_read():
    shelf = books.all_books(_db())
    return render_template("next.html", books=shelf, places=suggestions.PLACES, authors=suggestions.favourite_authors(shelf))


@bp.get("/sort")
def sort_page():
    return render_template("sort.html", books=books.all_books(_db()), pile=sorting.waiting(_db()))


@bp.post("/api/sort/<int:item_id>")
def sort_one(item_id):
    return _found(sorting.answer(_db(), item_id, _body(), current_app.config["COVERS_DIR"]))


@bp.post("/api/sort/<int:item_id>/undo")
def sort_undo(item_id):
    return _found(sorting.undo(_db(), item_id))


@bp.get("/covers/<name>")
def cover(name):
    # File names are content hashes, so a cover never changes under its name.
    resp = send_from_directory(current_app.config["COVERS_DIR"], name, max_age=31536000)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@bp.get("/api/books")
def list_books():
    return jsonify(books.all_books(_db()))


@bp.post("/api/books")
def add_book():
    return jsonify(books.add(_db(), _body())), 201


@bp.patch("/api/books/<int:book_id>")
def update_book(book_id):
    return _found(books.update(_db(), book_id, _body()))


@bp.delete("/api/books/<int:book_id>")
def remove_book(book_id):
    return jsonify(ok=True) if books.remove(_db(), book_id) else _found(None)


@bp.post("/api/books/<int:book_id>/restore")
def restore_book(book_id):
    return _found(books.restore(_db(), book_id))


@bp.post("/api/books/<int:book_id>/request")
def request_book(book_id):
    """Ask for a book: posts it to Discord, and only then marks it as asked for."""
    book = books.get(_db(), book_id)
    if not book:
        return _found(None)
    if book["status"] != "want":
        raise books.BookError("Only books that are up next can be asked for.")
    cfg = current_app.config
    file = cfg["COVERS_DIR"] / book["cover"] if book["cover"] else None
    notify.send_request(cfg["DISCORD_WEBHOOK_URL"], book, cfg["NOOK_NAME"],
                        url_for("nook.index", _external=True) + f"#book-{book_id}",
                        file.read_bytes() if file and file.is_file() else None)
    return _found(books.mark(_db(), book_id, "requested_at"))


@bp.post("/api/books/<int:book_id>/ready")
def book_ready(book_id):
    return _found(books.mark(_db(), book_id, "ready_at"))


@bp.get("/api/books/<int:book_id>/covers")
def cover_choices(book_id):
    """Cover ids to pick from: every edition of the work, or a title search if it was added by hand."""
    book = books.get(_db(), book_id)
    if not book:
        return _found(None)
    ids = openlibrary.cover_choices(book["ol_key"]) if book["ol_key"] else []
    if not ids:
        ids = [b["cover_id"] for b in openlibrary.search(f"{book['title']} {book['author']}") if b["cover_id"]]
    return jsonify(ids)


@bp.post("/api/books/<int:book_id>/cover")
def set_cover(book_id):
    """Either {"cover_id": n} (Open Library) or an uploaded picture in the form field "file"."""
    if not books.get(_db(), book_id):
        return _found(None)
    if "file" in request.files:
        raw = request.files["file"].read()
    else:
        cover_id = _body().get("cover_id")
        if not isinstance(cover_id, int) or isinstance(cover_id, bool) or cover_id < 1:
            raise books.BookError("Pick a cover or choose a picture.")
        raw = openlibrary.fetch_cover(cover_id)
    folder = current_app.config["COVERS_DIR"]
    return _found(books.set_cover(_db(), book_id, covers.save(raw, folder), folder))


@bp.delete("/api/books/<int:book_id>/cover")
def clear_cover(book_id):
    return _found(books.set_cover(_db(), book_id, None, current_app.config["COVERS_DIR"]))


@bp.get("/api/search")
def search():
    q = request.args.get("q", "").strip()
    return jsonify(openlibrary.search(q) if len(q) >= 2 else [])
