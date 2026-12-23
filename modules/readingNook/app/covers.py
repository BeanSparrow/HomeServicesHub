"""Cover images: store a clean, resized copy and pick the spine colours from it.

Every image is decoded and re-encoded, so only real pictures end up in /data/covers.
"""
from __future__ import annotations

import colorsys
import hashlib
import io
import warnings
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_SIZE = (640, 960)
MAX_PIXELS = 60_000_000
MIN_SIDE = 40                    # Open Library answers some missing covers with a 1x1 image
LIGHT_INK, DARK_INK = "#fbf6ea", "#1c1a17"

# Cloth colours for books without a cover.
CLOTH = ["#7d2e3b", "#23495a", "#31573f", "#a8622a", "#4c3f6b", "#8c7430", "#2d2f45", "#9b4a56", "#4a6d70", "#5c3a2b"]


class CoverError(ValueError):
    """The image can't be used. The message is shown to the reader."""


def _rgb(hex_: str) -> tuple[int, int, int]:
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(rgb)


def _luminance(rgb) -> float:
    ch = [c / 255 / 12.92 if c / 255 <= 0.03928 else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(_rgb(a)), _luminance(_rgb(b))), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def ink_for(spine: str) -> str:
    return max((LIGHT_INK, DARK_INK), key=lambda ink: contrast(spine, ink))


def cloth(title: str, author: str) -> dict:
    """Stable colours for a book that has no cover."""
    n = int(hashlib.sha1(f"{title}|{author}".lower().encode()).hexdigest(), 16)
    spine = CLOTH[n % len(CLOTH)]
    return {"spine": spine, "ink": LIGHT_INK, "accent": "#e3b965"}


def _like_cloth(rgb) -> tuple[int, int, int]:
    """Screen-bright cover colours look like neon on a spine: hold back the saturation."""
    h, light, sat = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    return tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, min(light, 0.86), min(sat, 0.62)))


def colours(img: Image.Image) -> dict:
    """The cover's main colour for the spine, readable ink, and a second colour for its trim."""
    small = img.convert("RGB").resize((48, 72)).quantize(colors=10, method=Image.Quantize.MEDIANCUT)
    pal = small.getpalette()
    swatches = [(count, tuple(pal[i * 3:i * 3 + 3])) for count, i in small.getcolors()]

    def weight(item):
        count, rgb = item
        _, light, sat = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
        vivid = sat * (1 - abs(2 * light - 1))        # 0 for greys, white and black
        return count * (0.25 + 1.6 * vivid)

    ranked = [_hex(_like_cloth(rgb)) for _, rgb in sorted(swatches, key=weight, reverse=True)]
    spine = ranked[0]
    ink = ink_for(spine)
    # Mid-tones suit neither ink: shade them a little until the lettering is readable (WCAG AA).
    while contrast(spine, ink) < 4.6:
        spine = _hex(round(c * 0.95) if ink == LIGHT_INK else min(255, round(c * 1.05) + 1) for c in _rgb(spine))
    accent = next((c for c in ranked[1:] if contrast(c, spine) >= 2.6), ink)
    return {"spine": spine, "ink": ink, "accent": accent}


def save(raw: bytes, folder: Path) -> dict:
    """Returns {cover, spine, ink, accent}."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(raw))
            if img.width * img.height > MAX_PIXELS:
                raise CoverError("That picture is too large.")
            img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise CoverError("That file isn't a picture I can read. Try a JPG or PNG.") from exc
    if min(img.size) < MIN_SIDE:
        raise CoverError("That picture is too small to use as a cover.")
    img.thumbnail(MAX_SIZE)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=86, optimize=True, progressive=True)
    data = buf.getvalue()
    name = hashlib.sha1(data).hexdigest()[:20] + ".jpg"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return {"cover": name, **colours(img)}
