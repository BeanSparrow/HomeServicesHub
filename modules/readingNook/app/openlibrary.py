"""Open Library (openlibrary.org): free book search and cover art, no key needed.

Only the search text and Open Library ids are sent. Reviews and dates never leave the house.
"""
from __future__ import annotations

import re
import threading
import time

import requests

API = "https://openlibrary.org"
COVERS = "https://covers.openlibrary.org"
HEADERS = {"User-Agent": "ReadingNook/0.1 (self-hosted book shelf)"}
TIMEOUT = (4, 10)
MAX_COVER_BYTES = 10 * 1024 * 1024
WORK_RE = re.compile(r"^OL\d{1,12}W$")
CACHE_SECONDS, CACHE_MAX = 3600, 200

_cache: dict[tuple, tuple[float, list]] = {}
_lock = threading.Lock()


class LookupFailed(Exception):
    """Open Library couldn't be reached or answered badly."""


def _get(url: str, **params) -> dict:
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as exc:
        raise LookupFailed("Couldn't reach the book catalog. Try again in a moment.") from exc
    return data if isinstance(data, dict) else {}


def _cached(key: tuple, load):
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    value = load()
    with _lock:
        if len(_cache) >= CACHE_MAX:
            _cache.pop(next(iter(_cache)))
        _cache[key] = (now, value)
    return value


def _int(value, low: int, high: int) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high else None


def _book(doc: dict) -> dict | None:
    key = str(doc.get("key", "")).rsplit("/", 1)[-1]
    title = str(doc.get("title") or "").strip()
    if not title or not WORK_RE.match(key):
        return None
    authors = [str(a) for a in (doc.get("author_name") or []) if a]
    return {
        "ol_key": key,
        "title": title[:300],
        "author": ", ".join(authors[:2])[:200],
        "published": _int(doc.get("first_publish_year"), 1, 9999),
        "pages": _int(doc.get("number_of_pages_median"), 1, 20000),
        "cover_id": _int(doc.get("cover_i"), 1, 10**12),
    }


def search(query: str, limit: int = 18) -> list[dict]:
    query = " ".join(query.split())[:200]

    def load():
        data = _get(f"{API}/search.json", q=query, limit=limit,
                    fields="key,title,author_name,first_publish_year,cover_i,number_of_pages_median")
        books = [b for b in map(_book, data.get("docs") or []) if b]
        # Entries without a cover are mostly duplicates and study guides: keep them, but last.
        return sorted(books, key=lambda b: b["cover_id"] is None)

    return _cached(("search", query.lower(), limit), load)


def cover_choices(ol_key: str, limit: int = 24) -> list[int]:
    """Cover ids from every edition of a work."""
    if not WORK_RE.match(ol_key or ""):
        return []

    def load():
        entries = _get(f"{API}/works/{ol_key}/editions.json", limit=100).get("entries") or []
        # English editions first; the order within each group is Open Library's.
        entries.sort(key=lambda e: {"key": "/languages/eng"} not in (e.get("languages") or []))
        ids = [c for e in entries for c in (e.get("covers") or [])[:1] if _int(c, 1, 10**12)]
        return list(dict.fromkeys(ids))[:limit]

    return _cached(("covers", ol_key), load)


def fetch_cover(cover_id: int) -> bytes:
    try:
        with requests.get(f"{COVERS}/b/id/{int(cover_id)}-L.jpg", params={"default": "false"},
                          headers=HEADERS, timeout=TIMEOUT, stream=True) as r:
            r.raise_for_status()
            data = bytearray()
            for chunk in r.iter_content(65536):
                data += chunk
                if len(data) > MAX_COVER_BYTES:
                    raise LookupFailed("That cover is too large.")
            return bytes(data)
    except requests.RequestException as exc:
        raise LookupFailed("Couldn't download that cover. Try again in a moment.") from exc
