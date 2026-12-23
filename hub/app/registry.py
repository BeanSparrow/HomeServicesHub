"""Module registry: reads modules.yaml and polls each module's contract endpoints.

Contract (every module, internal port 5000):
  GET /api/health    {status: ok|degraded|down, detail}
  GET /api/manifest  {id, name, icon, color, version, description, has_widget}
  GET /api/widget    {type: stat|list|status, ...}
  GET /api/alerts    [{level: info|warn|crit, text, link}]
  GET /api/admin     optional, read only when the Admin page opens:
                     {storage: {used, free, total, note}, links: [{text, path}]}
"""
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait

import requests
import yaml

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ICON_RE = re.compile(r"^[a-z-]{1,32}$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
WIDGET_TYPES = {"stat", "list", "status"}
STATES = {"ok", "warn", "crit", "off"}
LEVELS = {"info", "warn", "crit"}
MAX_ITEMS = 8

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="registry")
_cache = {"at": 0.0, "data": None}
_cache_lock = threading.Lock()


def load_modules(path) -> list[dict]:
    try:
        with open(path, encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
    except FileNotFoundError:
        log.warning("modules file not found: %s", path)
        return []
    except yaml.YAMLError as exc:
        log.error("invalid modules file %s: %s", path, exc)
        return []

    modules, seen = [], set()
    for entry in raw.get("modules") or []:
        mid = str(entry.get("id", ""))
        if not ID_RE.match(mid) or mid in seen or not entry.get("url"):
            log.warning("skipping invalid module entry: %r", entry)
            continue
        seen.add(mid)
        path_ = "/" + str(entry.get("path") or f"/{mid}/").strip("/") + "/"
        modules.append({
            "id": mid,
            "url": str(entry["url"]).rstrip("/"),
            "path": path_,
            "enabled": entry.get("enabled", True) is not False,
            # "dashboard" (tile on the home screen) or "admin" (listed under Admin > Admin tools only)
            "placement": "admin" if entry.get("placement") == "admin" else "dashboard",
        })
    return modules


# ---------- sanitising (the hub renders module data; never trust it blindly) ----------

def _s(value, limit=120) -> str:
    return str(value if value is not None else "")[:limit]


def _clean_manifest(m: dict, mid: str) -> dict:
    m = m if isinstance(m, dict) else {}
    icon = _s(m.get("icon"), 32)
    color = _s(m.get("color"), 7)
    return {
        "name": _s(m.get("name") or mid, 40),
        "icon": icon if ICON_RE.match(icon) else "grid",
        "color": color if COLOR_RE.match(color) else "#2f6f5e",
        "version": _s(m.get("version"), 20),
        "description": _s(m.get("description"), 200),
        "has_widget": bool(m.get("has_widget")),
    }


def _clean_widget(w) -> dict | None:
    if not isinstance(w, dict) or w.get("type") not in WIDGET_TYPES:
        return None
    items = []
    for it in (w.get("items") or [])[:MAX_ITEMS]:
        if not isinstance(it, dict):
            continue
        state = it.get("state")
        items.append({
            "label": _s(it.get("label"), 60),
            "text": _s(it.get("text"), 80),
            "value": _s(it.get("value"), 16),
            "unit": _s(it.get("unit"), 10),
            "meta": _s(it.get("meta"), 40),
            "state": state if state in STATES else None,
        })
    return {"type": w["type"], "items": items, "empty": _s(w.get("empty"), 80)}


def _clean_alerts(alerts, mod) -> list[dict]:
    out = []
    for a in (alerts if isinstance(alerts, list) else [])[:5]:
        if not isinstance(a, dict) or not a.get("text"):
            continue
        link = _s(a.get("link"), 200)
        # Only allow links inside the module's own path (relative), else the module root.
        if not link.startswith("/") or link.startswith("//"):
            link = mod["path"] + link.lstrip("./") if link and "://" not in link else mod["path"]
        out.append({
            "module": mod["id"],
            "level": a.get("level") if a.get("level") in LEVELS else "info",
            "text": _s(a.get("text"), 140),
            "link": link,
        })
    return out


# ---------- polling ----------

def _get(session, url, timeout):
    r = session.get(url, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _clean_admin(info, mod) -> dict:
    """{storage: {used, free, total, note} | None, links: [{text, url}]}"""
    info = info if isinstance(info, dict) else {}
    raw, storage = info.get("storage"), None
    if isinstance(raw, dict) and all(isinstance(raw.get(k), (int, float)) and raw[k] >= 0 for k in ("used", "free", "total")):
        storage = {"used": raw["used"], "free": raw["free"], "total": raw["total"], "note": _s(raw.get("note"), 160)}
    links = []
    for link in (info.get("links") if isinstance(info.get("links"), list) else [])[:5]:
        path = _s(link.get("path"), 200) if isinstance(link, dict) else ""
        if path and link.get("text") and "://" not in path:
            links.append({"text": _s(link["text"], 60), "url": mod["path"] + path.lstrip("./")})   # always inside the module
    return {"storage": storage, "links": links}


def admin_info(modules: list[dict], timeout: float) -> dict[str, dict]:
    """What online modules report for the Admin page, by module id. Most have no /api/admin; they are left out."""
    def ask(mod):
        with requests.Session() as s:
            return _clean_admin(_get(s, f"{mod['url']}/api/admin", timeout), mod)

    futures = {m["id"]: _pool.submit(ask, m) for m in modules if m["online"]}
    wait(futures.values(), timeout=timeout + 1)
    return {mid: f.result() for mid, f in futures.items() if f.done() and f.exception() is None}


def poll_module(mod: dict, timeout: float) -> dict:
    result = {
        "id": mod["id"], "path": mod["path"], "url": mod["url"], "enabled": mod["enabled"],
        "placement": mod["placement"], "status": "down", "detail": "", "online": False,
        "manifest": _clean_manifest({}, mod["id"]), "widget": None, "alerts": [],
    }
    if not mod["enabled"]:
        result["status"] = "disabled"
        return result
    with requests.Session() as s:
        try:
            health = _get(s, f"{mod['url']}/api/health", timeout)
        except Exception as exc:  # offline / not started / bad JSON
            result["detail"] = type(exc).__name__
            return result
        status = health.get("status") if isinstance(health, dict) else None
        result["status"] = status if status in {"ok", "degraded", "down"} else "ok"
        result["detail"] = _s(health.get("detail") if isinstance(health, dict) else "", 120)
        result["online"] = result["status"] != "down"
        try:
            result["manifest"] = _clean_manifest(_get(s, f"{mod['url']}/api/manifest", timeout), mod["id"])
        except Exception:
            pass
        if result["manifest"]["has_widget"]:
            try:
                result["widget"] = _clean_widget(_get(s, f"{mod['url']}/api/widget", timeout))
            except Exception:
                pass
        try:
            result["alerts"] = _clean_alerts(_get(s, f"{mod['url']}/api/alerts", timeout), mod)
        except Exception:
            pass
    return result


def snapshot(modules_file, ttl: float, timeout: float, force: bool = False) -> dict:
    with _cache_lock:
        if not force and _cache["data"] and time.time() - _cache["at"] < ttl:
            return _cache["data"]
    modules = load_modules(modules_file)
    futures = [_pool.submit(poll_module, m, timeout) for m in modules]
    # One deadline for the whole poll. A per-request timeout doesn't cover DNS: a stopped module's
    # container name can take 4-8 s to fail to resolve on Docker's network, which would stall the
    # dashboard and every caller of /api/modules. Late modules are reported offline this round.
    wait(futures, timeout=timeout + 1)
    results = []
    for m, f in zip(modules, futures):
        if f.done() and f.exception() is None:
            results.append(f.result())
        else:
            results.append({
                "id": m["id"], "path": m["path"], "url": m["url"], "enabled": m["enabled"],
                "placement": m["placement"], "status": "down", "detail": "Timeout", "online": False,
                "manifest": _clean_manifest({}, m["id"]), "widget": None, "alerts": [],
            })
    data = {"generated_at": time.time(), "modules": results}
    with _cache_lock:
        _cache.update(at=time.time(), data=data)
    return data
