"""Module discovery and tool forwarding.

The hub knows which modules exist and their internal URLs (GET /api/modules). Each online module may
expose tools (GET /api/tools). The gateway names them "<module>__<tool>" and forwards calls to
POST <module-url>/api/tools/<tool> over the internal Docker network.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

log = logging.getLogger(__name__)
SEP = "__"
TIERS = ("read", "write", "protected")


class Upstream:
    def __init__(self, hub_url: str, self_id: str, ttl: float = 30, timeout: float = 3):
        self.hub_url, self.self_id, self.ttl, self.timeout = hub_url, self_id, ttl, timeout
        self._lock = threading.Lock()
        self._cache = {"at": 0.0, "modules": [], "tools": {}, "errors": {}}
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="upstream")

    # ----- discovery -----

    def _fetch_modules(self) -> list[dict]:
        # Generous: this runs in the background refresher, and the hub may be polling a slow module.
        r = requests.get(f"{self.hub_url}/api/modules", timeout=max(self.timeout, 10))
        r.raise_for_status()
        return [m for m in r.json() if m.get("online") and m.get("id") != self.self_id]

    def _fetch_tools(self, module: dict) -> tuple[dict, list | None, str | None]:
        try:
            r = requests.get(f"{module['url']}/api/tools", timeout=self.timeout)
            if r.status_code == 404:
                return module, [], None  # module has no tools
            r.raise_for_status()
            return module, r.json(), None
        except (requests.RequestException, ValueError) as exc:
            return module, None, f"{type(exc).__name__}: {exc}"[:200]

    def refresh(self, force: bool = False) -> dict:
        with self._lock:
            if not force and time.time() - self._cache["at"] < self.ttl:
                return self._cache
        try:
            modules = self._fetch_modules()
        except (requests.RequestException, ValueError) as exc:
            log.warning("hub module list unavailable: %s", exc)
            with self._lock:
                self._cache["errors"] = {"hub": str(exc)[:200]}
                return self._cache  # keep serving the last known catalog
        tools, errors, summary = {}, {}, []
        for module, items, err in self._pool.map(self._fetch_tools, modules):
            mid = module["id"]
            count = 0
            if err:
                errors[mid] = err
            for t in items or []:
                if not isinstance(t, dict) or t.get("tier") not in TIERS or not t.get("name"):
                    continue
                full = f"{mid}{SEP}{t['name']}"
                tools[full] = {
                    "full_name": full, "module": mid, "module_name": (module.get("manifest") or {}).get("name", mid),
                    "name": t["name"], "tier": t["tier"], "description": str(t.get("description", ""))[:2000],
                    "input_schema": t.get("input_schema") or {"type": "object", "properties": {}},
                    "url": module["url"],
                }
                count += 1
            summary.append({"id": mid, "name": (module.get("manifest") or {}).get("name", mid),
                            "status": module.get("status"), "tools": count, "error": err})
        with self._lock:
            self._cache = {"at": time.time(), "modules": summary, "tools": tools, "errors": errors}
            return self._cache

    def peek(self) -> dict:
        """The last known state, without contacting anything.

        The hub polls this module's /api/health and /api/widget, and refresh() calls the hub's
        /api/modules, which polls every module again. Calling refresh() from those endpoints makes
        a loop that times out (tile missing, status "degraded"), so they must use peek().
        """
        with self._lock:
            return self._cache

    def start_background(self, interval: float | None = None) -> None:
        """Keep the cache warm from a daemon thread, so peek() stays current."""
        interval = interval or self.ttl

        def loop():
            while True:
                try:
                    cache = self.refresh(force=True)
                except Exception:  # never let the refresher die
                    log.exception("background refresh failed")
                    cache = {"errors": {"hub": "exception"}}
                # Hub unreachable (e.g. it's restarting): retry soon, so "degraded" clears quickly.
                time.sleep(min(5, interval) if "hub" in cache.get("errors", {}) else interval)

        threading.Thread(target=loop, name="upstream-refresh", daemon=True).start()

    def catalog(self) -> dict:
        return self.refresh()["tools"]

    def modules(self) -> list[dict]:
        return self.refresh()["modules"]

    # ----- calls -----

    def call(self, tool: dict, args: dict, context: dict, timeout: float) -> tuple[object, str | None]:
        """Forward a call. Returns (result, None) or (None, error_message)."""
        try:
            r = requests.post(f"{tool['url']}/api/tools/{tool['name']}",
                              json={"args": args, "context": context}, timeout=timeout)
        except requests.Timeout:
            return None, f"{tool['module_name']} did not answer within {int(timeout)} s"
        except requests.RequestException as exc:
            return None, f"{tool['module_name']} is unreachable ({type(exc).__name__})"
        try:
            body = r.json()
        except ValueError:
            return None, f"{tool['module_name']} returned an invalid response (HTTP {r.status_code})"
        if r.ok and "result" in body:
            return body["result"], None
        return None, str(body.get("error") or f"HTTP {r.status_code}")
