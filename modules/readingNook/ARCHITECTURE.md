# readingNook — Architecture (v0.2)

System context: [`docs/FDS.html`](../../docs/FDS.html) §8.7. Module contract: [root README](../../README.md#module-contract).

## Container

| Service | Internal URL | Public path |
|---|---|---|
| `nook` | `http://nook:5000` | `/nook/` (via Caddy, prefix stripped) |

Flask + gunicorn (2 workers × 4 threads). Needs outgoing internet for book lookups, covers and Discord. Without it, everything already on the shelf keeps working.

## Decisions

| Topic | Decision |
|---|---|
| Name | Set with `NOOK_NAME` in `.env`, so no personal name is committed. |
| Catalog | [Open Library](https://openlibrary.org): free, no key. Google Books was ruled out because it now needs an API key. |
| Covers | Downloaded once and kept in `data/covers`. While searching, thumbnails load straight from Open Library in the browser. |
| Dates | A day, a month or just a year, because old reads are half-remembered. "Finished, date unknown" is a valid state. |
| PIN | None. Anyone at home can edit. Removing a book only hides it (`deleted_at`), so it can be undone. |
| Requests | A Discord webhook. A book is marked as asked for only after Discord accepts the message. |
| Look | Its own room (wall, shelves, lamp) in `nook.css`. It sets the kit's color tokens too, so kit dialogs match. |

## Code map

| File | Responsibility |
|---|---|
| `app/__init__.py` | `MANIFEST`, app factory, migrations, module contract |
| `app/books.py` | The collection: validation, status and date rules, sort keys, totals |
| `app/covers.py` | Decodes, resizes and re-encodes pictures; picks spine, ink and trim colors |
| `app/openlibrary.py` | Search, cover choices, cover download (1 h cache per worker) |
| `app/notify.py` | Discord requests |
| `app/sorting.py` | The sort pile: answers and going back |
| `app/suggestions.py` | "Find your next read" links and favorite authors |
| `app/views.py` | Pages and JSON API |
| `app/tools/` | AI tools, one per file (`__init__.py` is the shared registry) |
| `app/static/core.js` | Shared state, dates, drawn covers, spines, stars, panels and layers |
| `app/static/shelf.js` | Stand, shelf packing, sorting and the rearranging animation |
| `app/static/find.js` | Look up and add |
| `app/static/sort.js` | Sorting page |
| `tools/load_sort_pile.py` | Command-line loader for the sort pile |
| `app/static/card.js` | The open book: flight, stamps, stars, review, covers, requests |

## Rules

- **Status follows the dates.** Stamping *Started* moves a book from `want` to `reading`; stamping *Finished* moves it to `finished`; clearing a stamp moves it back. An explicit `status` wins. A `want` book has no dates.
- **Partial dates** compare only as far as both are known: started 2025-06-10 and finished 2025 is fine.
- **Duplicates** (same Open Library work, or same title and author) return 409 with the existing book.
- **The sort pile** is separate from `books`, so waiting books never count. An answer creates the book (or finds the one already there); going back removes only a book that sorting created.
- **Spines:** width comes from the page count, height and trim from a hash of the title, color from the cover. Lettering always has a contrast of at least 4.5:1.

## API

| Route | |
|---|---|
| `GET /`, `GET /next`, `GET /sort` | Shelf; Find your next read; Sort your books |
| `GET /covers/<name>` | Stored cover (the name is a content hash, cached for a year) |
| `GET, POST /api/books` | List, add |
| `PATCH, DELETE /api/books/<id>`, `POST …/restore` | Edit, remove, undo |
| `GET …/covers`, `POST, DELETE …/cover` | Choices; set (`{cover_id}` or an uploaded `file`, 12 MB at most); drawn cover |
| `POST …/request`, `POST …/ready` | Ask through Discord; mark as loaded |
| `POST /api/sort/<id>`, `POST …/undo` | `{answer: finished, reading, want or skip}`, with optional `finished` and `rating`; go back |
| `GET /api/search?q=` | Open Library search |

Contract endpoints read only the local database. Alerts: one `info` per open request.

## Data

`data/nook.db` (WAL): `books(id, title, author, published, pages, ol_key, status, started, finished, rating, review, cover, spine, ink, accent, requested_at, ready_at, added_at, updated_at, deleted_at)`, `sort_pile(id, title, author, published, pages, ol_key, cover, spine, ink, accent, loaded, opened, answer, book_id, made_book)` and `schema_migrations`. Covers are JPEGs of at most 640×960 in `data/covers/`.

## Privacy and security

- Search text goes to Open Library, including the titles and authors of books being loaded onto the sort pile. Title, author, year, pages and cover go to Discord when a book is asked for. Ratings, dates and reviews are never sent to either.
- The webhook URL is checked against Discord's format, kept out of logs and error messages, and never sent to the browser.
- Uploaded pictures are always decoded and re-encoded. The server downloads covers by numeric id only, never from a URL someone typed.

## Limits

- One reading per book: a re-read replaces the dates.
- Removed books stay in the database; there is no page to list them after the undo message is gone.
