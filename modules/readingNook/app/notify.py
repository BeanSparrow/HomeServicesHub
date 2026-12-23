"""Book requests, sent to a Discord channel through a webhook.

The webhook URL is a secret (anyone who has it can post), so it lives in .env and is never logged.
"""
from __future__ import annotations

import json
import logging
import re

import requests

log = logging.getLogger(__name__)
WEBHOOK_RE = re.compile(r"^https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\d+/[\w-]+$")


class NotifyError(Exception):
    """The request wasn't delivered. The message is shown to the reader."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def send_request(webhook: str, book: dict, nook_name: str, link: str | None, cover: bytes | None) -> None:
    if not webhook:
        raise NotifyError("Requests aren't set up yet. Add DISCORD_WEBHOOK_URL to the module's .env file.", 503)
    if not WEBHOOK_RE.match(webhook):
        raise NotifyError("DISCORD_WEBHOOK_URL in the .env file isn't a Discord webhook address.", 503)

    facts = [book["author"], str(book["published"] or ""), f"{book['pages']} pages" if book["pages"] else ""]
    embed = {
        "title": book["title"][:250],
        "description": " · ".join(f for f in facts if f)[:500],
        "color": int(book["spine"][1:], 16),
        "footer": {"text": "Once it's loaded, open the book and tap “It's on the Nook”."},
    }
    if link:
        embed["url"] = link
    payload = {
        "username": re.sub("discord|clyde", "", nook_name, flags=re.I).strip()[:80] or "Reading Nook",  # names Discord refuses
        "content": "📚 New book request",
        "embeds": [embed],
        "allowed_mentions": {"parse": []},       # a title containing @everyone must not ping anyone
    }
    try:
        if cover:
            embed["thumbnail"] = {"url": "attachment://cover.jpg"}
            r = requests.post(webhook, params={"wait": "true"}, timeout=(4, 10), data={"payload_json": json.dumps(payload)},
                              files={"files[0]": ("cover.jpg", cover, "image/jpeg")})
        else:
            r = requests.post(webhook, params={"wait": "true"}, timeout=(4, 10), json=payload)
    except requests.RequestException as exc:
        log.warning("Discord request failed: %s", type(exc).__name__)   # the exception text contains the URL
        raise NotifyError("Couldn't reach Discord, so nothing was sent. Try again in a moment.") from None
    if r.status_code == 429:
        raise NotifyError("Discord is busy. Try again in a minute.")
    if r.status_code in (401, 403, 404):
        raise NotifyError("Discord no longer accepts this webhook. Create a new one and update the .env file.")
    if r.status_code >= 300:
        log.warning("Discord answered HTTP %s", r.status_code)
        raise NotifyError("Discord didn't accept the request. Try again in a moment.")
