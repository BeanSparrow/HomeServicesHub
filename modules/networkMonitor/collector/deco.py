"""Deco session + raw endpoint adapter.

tplinkrouterc6u is used only for login/session/encryption. Endpoints are called directly
(see ARCHITECTURE.md §2 "Deco adapter") and parsed by collector.parsers.

Reliability rules (from the soak test):
  * one long-lived session; log in only when needed,
  * a dropped request gets one retry after 5 s,
  * failed logins back off 10 s -> 30 s -> 2 min -> 5 min,
  * one lock: the Deco allows a single admin session, so calls never run in parallel.
"""
from __future__ import annotations

import json
import logging
import threading
import time

import requests

log = logging.getLogger(__name__)

ENDPOINTS = {
    "clients": ("admin/client?form=client_list", {"operation": "read", "params": {"device_mac": "default"}}),
    "nodes": ("admin/device?form=device_list", {"operation": "read"}),
    "wlan": ("admin/wireless?form=wlan", {"operation": "read"}),
    "performance": ("admin/network?form=performance", {"operation": "read"}),
}
LOGIN_BACKOFF = (10, 30, 120, 300)
RETRY_DELAY = 5
REBOOT_QUIET_SECONDS = 180  # mesh is down after a reboot; don't hammer it


class DecoUnavailable(Exception):
    """The Deco can't be queried right now (backoff, dropped, stalled or rejected)."""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind  # backoff / dropped / stalled / rejected / error


def classify(exc: Exception) -> str:
    if isinstance(exc, requests.ConnectionError):
        return "dropped"
    if isinstance(exc, requests.Timeout) or "timed out" in str(exc).lower():
        return "stalled"
    if "authorize" in str(exc).lower():
        return "rejected"
    return "error"


class DecoSession:
    def __init__(self, host: str, password: str, timeout: int = 30, client_factory=None, sleep=time.sleep):
        self._factory = client_factory or self._default_factory
        self._host, self._password, self._timeout = host, password, timeout
        self._client = None
        self._logged_in = False
        self._login_failures = 0
        self._next_login_at = 0.0
        self._lock = threading.Lock()
        self._sleep = sleep
        self.last_login_error: str | None = None

    @staticmethod
    def _default_factory(host, password, timeout):
        from tplinkrouterc6u import TPLinkDecoClient
        return TPLinkDecoClient(host, password, verify_ssl=False, timeout=timeout)

    # ----- login -----

    def _ensure_login(self):
        if self._logged_in:
            return
        wait = self._next_login_at - time.monotonic()
        if wait > 0:
            raise DecoUnavailable(f"login backoff, next attempt in {int(wait)}s", "backoff")
        if self._client is None:
            self._client = self._factory(self._host, self._password, self._timeout)
        try:
            self._client.authorize()
        except Exception as exc:
            kind = classify(exc)
            delay = LOGIN_BACKOFF[min(self._login_failures, len(LOGIN_BACKOFF) - 1)]
            self._login_failures += 1
            self._next_login_at = time.monotonic() + delay
            self.last_login_error = f"{kind}: {exc}"
            log.warning("Deco login failed (%s); retrying in %ss: %s", kind, delay, exc)
            raise DecoUnavailable(f"login {kind}: {exc}", kind) from exc
        self._logged_in = True
        self._login_failures = 0
        self.last_login_error = None
        log.info("Deco session established")

    # ----- requests -----

    def read(self, name: str) -> dict:
        """Read one endpoint by name (see ENDPOINTS). Returns the raw response dict."""
        path, payload = ENDPOINTS[name]
        body = json.dumps(payload)
        with self._lock:
            self._ensure_login()
            try:
                return self._client.request(path, body) or {}
            except Exception as first:
                if classify(first) not in ("dropped", "stalled"):
                    self._logged_in = False  # unknown state: re-login next time
                    raise DecoUnavailable(f"{name}: {first}", classify(first)) from first
                log.info("Deco %s dropped (%s); retrying in %ss", name, type(first).__name__, RETRY_DELAY)
                self._sleep(RETRY_DELAY)
                try:
                    return self._client.request(path, body) or {}
                except Exception as second:
                    kind = classify(second)
                    if kind in ("dropped", "stalled", "rejected"):
                        self._logged_in = False
                    raise DecoUnavailable(f"{name}: {second}", kind) from second

    def reboot(self) -> None:
        """Reboot the WHOLE mesh (the API reboots every unit). Protected action."""
        with self._lock:
            self._ensure_login()
            try:
                self._client.reboot()
            finally:
                # The mesh drops off the network; wait before logging in again.
                self._logged_in = False
                self._next_login_at = time.monotonic() + REBOOT_QUIET_SECONDS

    def close(self) -> None:
        with self._lock:
            if self._client is not None and self._logged_in:
                try:
                    self._client.logout()
                    log.info("Deco session closed")
                except Exception as exc:
                    log.warning("Deco logout failed: %s", exc)
            self._logged_in = False

    @property
    def logged_in(self) -> bool:
        return self._logged_in
