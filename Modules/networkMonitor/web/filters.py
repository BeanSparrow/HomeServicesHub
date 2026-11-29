"""Jinja filters and template globals."""
from __future__ import annotations

from datetime import datetime

from . import MANIFEST
from .data import clock, parse

BAND_LABELS = {"2g": "2.4 GHz", "5g": "5 GHz", "6g": "6 GHz", "wired": "Wired"}


def ago(ts: str | None) -> str:
    t = parse(ts)
    if t is None:
        return "never"
    secs = (datetime.now() - t).total_seconds()
    if secs < 45:
        return "just now"
    if secs < 3600:
        return f"{round(secs / 60)} min ago"
    if secs < 86400:
        return f"{round(secs / 3600)} h ago"
    if secs < 7 * 86400:
        return f"{round(secs / 86400)} d ago"
    return t.strftime("%b %d")


def when(ts: str | None) -> str:
    """'Today 3:05 PM', 'Yesterday 9:12 AM', 'Nov 26 3:05 PM'."""
    t = parse(ts)
    if t is None:
        return "—"
    days = (datetime.now().date() - t.date()).days
    day = "Today" if days == 0 else "Yesterday" if days == 1 else t.strftime("%b %d").replace(" 0", " ")
    return f"{day} {clock(t)}"


def duration(seconds) -> str:
    if seconds is None:
        return "ongoing"
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"


def pct(value, digits=1) -> str:
    return "—" if value is None else f"{value:.{digits}f}%"


def ms(value) -> str:
    return "—" if value is None else f"{value:.1f} ms" if value < 100 else f"{value:.0f} ms"


def register(app):
    app.jinja_env.filters.update(ago=ago, when=when, duration=duration, pct=pct, ms=ms,
                                 band=lambda b: BAND_LABELS.get(b, b or "—"))

    @app.context_processor
    def inject():
        return {"kit": app.config["KIT_URL"], "module": MANIFEST}
