"""Download a year as a plain folder in a zip: photos, one text file per page, and the whole year as JSON.

2027/2027.json
2027/2027-01-03/Sam.txt
2027/2027-01-03/Sam-1.jpg
"""
from __future__ import annotations

import io
import json
import re
import zipfile

from . import pages, pictures


class _Pipe(io.RawIOBase):
    """Collects what the zip writer produces, so it can be sent piece by piece instead of being built on disk."""

    def __init__(self):
        self.parts, self.size = [], 0

    def writable(self):
        return True

    def write(self, data):
        self.parts.append(bytes(data))
        self.size += len(data)
        return len(data)

    def tell(self):
        return self.size

    def take(self) -> bytes:
        out, self.parts = b"".join(self.parts), []
        return out


def _safe(name: str) -> str:
    return re.sub(r"[^\w .-]", "", name).strip(" .") or "Someone"


def year_zip(db_path, photos_dir, year: int, today):
    """Yields the zip's bytes. Opens its own database connection: the request is over by the time this runs."""
    db = pages.connect(db_path)
    try:
        pipe, index = _Pipe(), []
        with zipfile.ZipFile(pipe, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
            for spread in pages.spreads(db, today, f"{year}-01-01", f"{year}-12-31"):
                folder = f"{year}/{spread['day']}"
                entry = {"day": spread["day"], "starred": spread["starred"], "pages": []}
                used = set()
                for page in spread["pages"]:
                    who = _safe(page["name"])
                    who = who if who.lower() not in used else f"{who}-{page['person_id']}"
                    used.add(who.lower())
                    files = {r["id"]: r["file"] for r in db.execute("SELECT id, file FROM photos WHERE page_id = ?", (page["id"],))}
                    photos, lines = [], [page["text"]] if page["text"] else []
                    for n, photo in enumerate(page["photos"], 1):
                        source = photos_dir / files[photo["id"]]
                        name = f"{who}-{n}{source.suffix}"
                        if source.is_file():
                            with open(source, "rb") as src, z.open(zipfile.ZipInfo(f"{folder}/{name}", _stamp(spread["day"])), "w", force_zip64=True) as dst:
                                while chunk := src.read(1024 * 1024):
                                    dst.write(chunk)
                                    yield pipe.take()
                        photos.append({"file": f"{spread['day']}/{name}", "caption": photo["caption"], "taken": photo["taken"]})
                        if photo["caption"]:
                            lines.append(f"[{name}] {photo['caption']}")
                    if lines:
                        z.writestr(zipfile.ZipInfo(f"{folder}/{who}.txt", _stamp(spread["day"])), "\n\n".join(lines) + "\n")
                    entry["pages"].append({"name": page["name"], "text": page["text"], "saved_at": page["saved_at"], "photos": photos})
                index.append(entry)
                yield pipe.take()
            notes = [{"name": n["name"], "text": n["text"]} for n in pages.closing_notes(db, year, today)]
            for n in notes:
                z.writestr(f"{year}/Closing note - {_safe(n['name'])}.txt", n["text"] + "\n")
            z.writestr(f"{year}/{year}.json", json.dumps({"year": year, "days": index, "closing_notes": notes}, indent=1, ensure_ascii=False))
        yield pipe.take()
    finally:
        db.close()


def _stamp(day: str):
    y, m, d = (int(x) for x in day.split("-"))
    return (max(y, 1980), m, d, 12, 0, 0)            # zip files can't hold earlier dates
