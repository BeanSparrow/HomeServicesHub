"""Places to find the next book. Links only: nothing about the collection is sent anywhere.

Each place was opened and checked on 2026-12-23.
"""
from __future__ import annotations

from urllib.parse import quote_plus

PLACES = [
    {"name": "The StoryGraph", "url": "https://www.thestorygraph.com/", "how": "Learns your taste",
     "about": "Tell it what you like and it recommends books by mood, pace and topic. Needs a free account.",
     "spine": "#1f5560", "ink": "#fbf6ea", "accent": "#7fd0c8"},
    {"name": "What Should I Read Next?", "url": "https://www.whatshouldireadnext.com/", "how": "Starts from one book",
     "about": "Type a book you loved and get a list of others its readers enjoyed.",
     "spine": "#b5532f", "ink": "#fff8ee", "accent": "#ffd9a0"},
    {"name": "Whichbook", "url": "https://www.whichbook.net/", "how": "Starts from a mood",
     "about": "Choose by mood, by kind of character, or by a spot on the world map. Good for lesser-known books.",
     "spine": "#5a3d73", "ink": "#fbf6ea", "accent": "#e6b7d9"},
    {"name": "Literature-Map", "url": "https://www.literature-map.com/", "how": "Starts from an author",
     "about": "Type an author and watch similar ones drift into place. The closer the name, the closer the taste.",
     "spine": "#26334f", "ink": "#fbf6ea", "accent": "#9dbbe8"},
    {"name": "Goodreads Choice Awards", "url": "https://www.goodreads.com/choiceawards", "how": "Readers' favorites",
     "about": "The year's best books in every genre, voted for by readers.",
     "spine": "#6b4a2b", "ink": "#fbf6ea", "accent": "#e7c88f"},
    {"name": "Books We Love", "url": "https://apps.npr.org/best-books/", "how": "Picked by people",
     "about": "NPR staff and critics choose hundreds of books a year. Filter by genre, length or feeling.",
     "spine": "#93293f", "ink": "#fbf6ea", "accent": "#f3b8a8"},
]


def favourite_authors(shelf: list[dict], limit: int = 8) -> list[dict]:
    """Authors ranked by stars, then by how many of their books have been read."""
    seen: dict[str, dict] = {}
    for b in shelf:
        name = b["author"].split(",")[0].strip()
        if not name or b["status"] != "finished" or (b["rating"] is not None and b["rating"] < 3.5):
            continue
        a = seen.setdefault(name.lower(), {"name": name, "stars": 0.0, "books": 0})
        a["books"] += 1
        a["stars"] = max(a["stars"], b["rating"] or 0)
    ranked = sorted(seen.values(), key=lambda a: (-a["stars"], -a["books"], a["name"]))[:limit]
    return [{"name": a["name"], "url": "https://www.literature-map.com/" + quote_plus(a["name"].lower())} for a in ranked]
