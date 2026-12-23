"""Photo files: keep the original untouched and make two smaller copies for the screen.

photos/2027-01/<name>.<ext>        original, exactly as uploaded
photos/2027-01/<name>.page.jpg     up to 1600 px, no camera or location data
photos/2027-01/<name>.tile.jpg     240 px square, for calendars
"""
from __future__ import annotations

import secrets
import shutil
import threading
from datetime import datetime
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

pillow_heif.register_heif_opener()
Image.MAX_IMAGE_PIXELS = None            # checked below, per format

# MPO is a JPEG with extra frames, which many phones make; the JPEG reader recognises it.
KINDS = {"JPEG": ("jpg", "image/jpeg"), "MPO": ("jpg", "image/jpeg"), "PNG": ("png", "image/png"),
         "WEBP": ("webp", "image/webp"), "HEIF": ("heic", "image/heic")}
MAX_PIXELS, MAX_PIXELS_JPEG = 80_000_000, 220_000_000      # JPEGs are shrunk while decoding, so they may be larger
PAGE, TILE = 1600, 240
STOP_BELOW = 2 * 1024 ** 3               # no uploads when less than this is free
WARN_BELOW = 10 * 1024 ** 3

_one_at_a_time = threading.Lock()        # a large photo needs a lot of memory while it is decoded


class PhotoError(ValueError):
    """The message is shown to the person."""


def _taken(exif) -> str | None:
    try:
        raw = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)      # DateTimeOriginal, else DateTime
        when = datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S")
        return when.isoformat() if when.year >= 1900 else None
    except (ValueError, TypeError, KeyError, SyntaxError, AttributeError):
        return None


def free_space(folder: Path) -> tuple[int, int]:
    usage = shutil.disk_usage(folder)
    return usage.free, usage.total


def store(stream, folder: Path, now: datetime) -> dict:
    """Save an uploaded file. Returns {file, kind, w, h, taken, bytes}."""
    if free_space(folder)[0] < STOP_BELOW:
        raise PhotoError("Storage is nearly full, so photos can't be added right now. See Admin > Storage.")
    month = now.strftime("%Y-%m")
    name = secrets.token_hex(12)
    (folder / month).mkdir(parents=True, exist_ok=True)
    draft = folder / month / f"{name}.part"
    made = [draft]
    try:
        with open(draft, "wb") as out:
            shutil.copyfileobj(stream, out, 1024 * 1024)
        with _one_at_a_time, Image.open(draft, formats=["JPEG", "PNG", "WEBP", "HEIF"]) as img:
            kind = img.format
            if img.width * img.height > (MAX_PIXELS_JPEG if kind in ("JPEG", "MPO") else MAX_PIXELS):
                raise PhotoError("That photo is too large.")
            taken = _taken(img.getexif())
            w, h = img.size
            if img.getexif().get(0x0112) in (5, 6, 7, 8):
                w, h = h, w
            img.draft("RGB", (PAGE, PAGE))
            pic = ImageOps.exif_transpose(img)
            if pic.mode in ("RGBA", "LA", "PA", "P"):
                pic = pic.convert("RGBA")
                pic = Image.alpha_composite(Image.new("RGBA", pic.size, "white"), pic)
            pic = pic.convert("RGB")
            profile = img.info.get("icc_profile")
        page, tile = (folder / month / f"{name}.{size}.jpg" for size in ("page", "tile"))
        made += [page, tile]
        pic.thumbnail((PAGE, PAGE), Image.Resampling.LANCZOS)
        pic.save(page, "JPEG", quality=84, progressive=True, optimize=True, icc_profile=profile)
        ImageOps.fit(pic, (TILE, TILE), Image.Resampling.LANCZOS).save(tile, "JPEG", quality=74, icc_profile=profile)
        original = folder / month / f"{name}.{KINDS[kind][0]}"
        draft.replace(original)
        made.append(original)
    except PhotoError:
        _forget(made)
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, SyntaxError, ValueError, EOFError) as exc:
        _forget(made)
        raise PhotoError("That file isn't a photo I can read. JPG, PNG, WebP and iPhone photos work.") from exc
    except OSError as exc:
        _forget(made)
        full = getattr(exc, "errno", None) == 28
        raise PhotoError("Storage is full." if full else "That photo is damaged or didn't arrive whole. Try it again.") from exc
    return {"file": f"{month}/{original.name}", "kind": kind, "w": w, "h": h, "taken": taken,
            "bytes": sum(p.stat().st_size for p in (original, page, tile))}


def path_of(file: str, size: str) -> str:
    return file if size == "original" else f"{file.rsplit('.', 1)[0]}.{size}.jpg"


def erase(file: str, folder: Path) -> None:
    _forget([folder / path_of(file, size) for size in ("original", "page", "tile")])


def _forget(paths) -> None:
    for path in paths:
        path.unlink(missing_ok=True)
