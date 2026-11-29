"""Calls to the hub's internal API (PIN verify, audit, members)."""
from __future__ import annotations

import logging
import time

import requests
from flask import current_app, request

from . import MANIFEST

log = logging.getLogger(__name__)
_members_cache = {"at": 0.0, "names": []}


def verify_pin(pin: str):
    """Returns (user_dict, None) or (None, (error, http_status))."""
    try:
        r = requests.post(f"{current_app.config['HUB_URL']}/api/internal/pin/verify",
                          json={"pin": pin, "client": request.remote_addr, "module": MANIFEST["id"]}, timeout=5)
    except requests.RequestException:
        return None, ("Hub unreachable, cannot verify PIN", 503)
    if r.status_code == 200:
        return r.json()["user"], None
    try:
        err = r.json().get("error", "PIN rejected")
    except ValueError:
        err = "PIN rejected"
    return None, (err, r.status_code if r.status_code in (401, 429) else 502)


def audit(user: str, action: str, detail: str | None = None) -> None:
    try:
        requests.post(f"{current_app.config['HUB_URL']}/api/internal/audit",
                      json={"user": user, "module": MANIFEST["id"], "action": action, "detail": detail}, timeout=3)
    except requests.RequestException:
        log.warning("audit failed: %s", action)


def member_names() -> list[str]:
    """Household member names for the owner picker (cached 60 s; empty if the hub is down)."""
    if time.time() - _members_cache["at"] < 60:
        return _members_cache["names"]
    try:
        r = requests.get(f"{current_app.config['HUB_URL']}/api/internal/users", timeout=2)
        names = [u["name"] for u in r.json()] if r.ok else []
    except (requests.RequestException, ValueError, KeyError, TypeError):
        names = _members_cache["names"]
    _members_cache.update(at=time.time(), names=names)
    return names
