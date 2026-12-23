"""Put a list of books on the sort pile, with covers and details from Open Library.

    python tools/load_sort_pile.py <list.json> [data folder, default ./data]

The list is JSON: [{"title", "author", "loaded": "2024-01-10", "opened": "2024-02-03", "published": 2018,
"cover_file": "picture next to the list.jpg", "search": "other search text"}]. Only title and author are required; what the
list says wins over Open Library. Keep the list in data/ (git-ignored). Safe to run again: known books are skipped.
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import books, covers, create_app, openlibrary, sorting  # noqa: E402


def look_up(item: dict, folder: Path) -> tuple[dict, bytes | None, str]:
    """Title and author stay as given; year, pages and cover come from the best match by the same author."""
    own = (folder / item["cover_file"]).read_bytes() if item.get("cover_file") else None
    surname = books.author_key(item["author"]).split(",")[0]
    key = books.title_key(item["title"]).split(":")[0]
    try:
        hits = [b for b in openlibrary.search(item.get("search") or f"{item['title']} {item['author']}")
                if surname in b["author"].lower() and (item.get("search") or books.title_key(b["title"]).startswith(key))]
        hit = next((b for b in hits if b["cover_id"]), hits[0] if hits else None)
        if not hit:
            return item, own, "no match"
        item = {**{k: hit[k] for k in ("published", "pages", "ol_key")}, **item}
        return item, own or (openlibrary.fetch_cover(hit["cover_id"]) if hit["cover_id"] else None), f"matched {hit['title']!r} ({hit['published']})"
    except openlibrary.LookupFailed as exc:
        return item, own, str(exc)


def main(list_file: str, data_dir: str = "data") -> None:
    os.environ["HSH_DATA_DIR"] = data_dir
    app = create_app()
    items = json.loads(Path(list_file).read_text(encoding="utf-8"))
    with ThreadPoolExecutor(3) as pool:          # be gentle with a free service
        found = list(pool.map(lambda item: look_up(item, Path(list_file).parent), items))
    db = books.connect(app.config["DB_PATH"])
    for item, picture, note in found:
        look = None
        if picture:
            try:
                look = covers.save(picture, app.config["COVERS_DIR"])
            except covers.CoverError as exc:
                note += f"; {exc}"
        added = sorting.put(db, item, look)
        print(f"{'added  ' if added else 'skipped'} {'cover' if look else '  -  '}  {item['title']} | {note}")
    print(f"{sorting.count(db)} waiting to be sorted")
    db.close()


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(*sys.argv[1:])
