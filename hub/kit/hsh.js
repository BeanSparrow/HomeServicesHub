/* ==========================================================================
   Home Services Hub — shared UI kit (served by the hub at /kit/hsh.js)
   Exposes window.HSH: api, toast, confirm, requestPin, protectedAction,
   icon, autoRefresh, startClock, modal. Also loads hsh-wallpaper.js (HSH.wallpaper).
   ========================================================================== */
(function () {
  "use strict";

  const KIT = (document.currentScript && document.currentScript.src.replace(/\/hsh\.js.*$/, "")) || "/kit";

  // Wallpapers (theme.js already set the glass look before first paint). Pages with their own scene, and pages
  // that don't load theme.js, do without.
  if (window.HSH && window.HSH.theme && document.documentElement.dataset.scene !== "own") {
    document.head.append(Object.assign(document.createElement("script"), { src: KIT + "/hsh-wallpaper.js" }));
  }

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "text") node.textContent = v;
      else if (k === "html") node.innerHTML = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (const c of [].concat(children || [])) if (c != null) node.append(c);
    return node;
  }

  function icon(name, cls) {
    const safe = /^[a-z-]+$/.test(name || "") ? name : "grid";
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "hsh-icon" + (cls ? " " + cls : ""));
    svg.setAttribute("aria-hidden", "true");
    const use = document.createElementNS(ns, "use");
    use.setAttribute("href", KIT + "/icons.svg#" + safe);
    svg.append(use);
    return svg;
  }

  /** fetch JSON; throws Error(message) with .status on non-2xx. */
  async function api(url, opts = {}) {
    const init = { method: opts.method || (opts.body ? "POST" : "GET"), headers: { Accept: "application/json" } };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    const res = await fetch(url, init);
    let data = null;
    try { data = await res.json(); } catch (_) { /* non-JSON */ }
    if (!res.ok) {
      const err = new Error((data && data.error) || res.statusText || "Request failed");
      err.status = res.status;
      err.data = data;
      throw err;
    }
    return data;
  }

  /* ---------- Toast ---------- */
  let toastHost;
  function toast(message, kind) {
    if (!toastHost) { toastHost = el("div", { class: "hsh-toasts", role: "status" }); document.body.append(toastHost); }
    const t = el("div", { class: "hsh-toast" + (kind === "crit" ? " hsh-toast--crit" : ""), text: message });
    toastHost.append(t);
    setTimeout(() => t.remove(), 3200);
  }

  /* ---------- Modal base ---------- */
  function openModal(content, onDismiss) {
    const opener = document.activeElement;
    const modal = el("div", { class: "hsh-modal", role: "dialog", "aria-modal": "true", tabindex: "-1" }, content);
    const backdrop = el("div", { class: "hsh-backdrop" }, modal);
    backdrop.addEventListener("click", (e) => { if (e.target === backdrop) onDismiss(); });
    document.body.append(backdrop);
    // Move focus into the dialog so Enter/Space can't re-trigger the button that opened it.
    modal.focus({ preventScroll: true });
    return {
      modal,
      close: () => { backdrop.remove(); if (opener && opener.focus) opener.focus({ preventScroll: true }); },
    };
  }

  /** Confirm dialog. Resolves true/false. */
  function confirm({ title = "Are you sure?", text = "", okText = "Confirm", danger = false } = {}) {
    return new Promise((resolve) => {
      let m;
      const done = (v) => { document.removeEventListener("keydown", onKey); m.close(); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); done(false); } };
      m = openModal([
        el("h2", { text: title }),
        text ? el("p", { class: "hsh-muted", text }) : null,
        el("div", { class: "hsh-modal__actions" }, [
          el("button", { class: "hsh-btn", type: "button", text: "Cancel", onclick: () => done(false) }),
          el("button", { class: "hsh-btn " + (danger ? "hsh-btn--danger" : "hsh-btn--primary"), type: "button", text: okText, onclick: () => done(true) }),
        ]),
      ], () => done(false));
      document.addEventListener("keydown", onKey);
    });
  }

  /**
   * PIN pad. PINs are exactly PIN_LENGTH digits; the pad submits by itself on the last digit.
   * onSubmit(pin) must return {ok:true, value?} or {ok:false, error}.
   * Resolves with the onSubmit value on success, or null if cancelled.
   */
  const PIN_LENGTH = 4;  // must match the hub's PIN rule (hub/app/pins.py)

  function requestPin({ title = "Enter your PIN", text = "", onSubmit } = {}) {
    const LEN = PIN_LENGTH;
    return new Promise((resolve) => {
      let pin = "", busy = false, m;
      const dots = el("div", { class: "hsh-pin__dots", "aria-hidden": "true" });
      const msg = el("div", { class: "hsh-pin__msg", role: "alert" });
      const render = () => {
        dots.replaceChildren(...Array.from({ length: LEN }, (_, i) => el("span", { class: i < pin.length ? "on" : "" })));
      };
      const finish = (value) => { document.removeEventListener("keydown", onKey); m.close(); resolve(value); };
      const press = (d) => {
        if (busy || pin.length >= LEN) return;
        pin += d; msg.textContent = ""; render();
        if (pin.length === LEN) setTimeout(submit, 120);  // auto-submit; the pause lets the last dot show
      };
      const back = () => { if (!busy) { pin = pin.slice(0, -1); render(); } };
      const submit = async () => {
        if (busy) return;
        if (pin.length !== LEN) { msg.textContent = `PIN is ${LEN} digits`; return; }
        busy = true;
        let result;
        try { result = onSubmit ? await onSubmit(pin) : { ok: true, value: pin }; }
        catch (e) { result = { ok: false, error: e.message || "Something went wrong" }; }
        busy = false;
        if (result && result.ok) return finish(result.value === undefined ? pin : result.value);
        pin = ""; render();
        msg.textContent = (result && result.error) || "Incorrect PIN";
        m.modal.classList.remove("hsh-pin--shake"); void m.modal.offsetWidth; m.modal.classList.add("hsh-pin--shake");
      };
      const key = (label, handler, cls, aria) =>
        el("button", { class: "hsh-btn " + (cls || ""), type: "button", "aria-label": aria || label, onclick: handler }, label);
      const pad = el("div", { class: "hsh-pin__pad" }, [
        ..."123456789".split("").map((d) => key(d, () => press(d))),
        key(icon("backspace"), back, "hsh-btn--ghost", "Delete"),
        key("0", () => press("0")),
        key(icon("check"), submit, "hsh-btn--primary", "Submit"),
      ]);
      const onKey = (e) => {
        if (/^\d$/.test(e.key)) press(e.key);
        else if (e.key === "Backspace") back();
        else if (e.key === "Enter") submit();
        else if (e.key === "Escape") finish(null);
        else return;
        e.preventDefault();
      };
      m = openModal([
        el("h2", { text: title }),
        text ? el("p", { class: "hsh-muted", text }) : null,
        dots, msg, pad,
        el("div", { class: "hsh-modal__actions" }, [
          el("button", { class: "hsh-btn hsh-btn--ghost", type: "button", text: "Cancel", onclick: () => finish(null) }),
        ]),
      ], () => finish(null));
      document.addEventListener("keydown", onKey);
      render();
    });
  }

  /**
   * Protected action: asks for a PIN, POSTs {...body, pin} to url.
   * The module verifies the PIN with the hub. Resolves with the JSON response, or null if cancelled.
   */
  function protectedAction({ title, text, url, body = {} }) {
    return requestPin({
      title: title || "PIN required",
      text,
      onSubmit: async (pin) => {
        try {
          const data = await api(url, { method: "POST", body: { ...body, pin } });
          return { ok: true, value: data };
        } catch (e) {
          if (e.status === 401 || e.status === 429) return { ok: false, error: e.message };
          throw e;
        }
      },
    });
  }

  /** Run fn now and every ms; pauses while the tab is hidden. */
  function autoRefresh(fn, ms) {
    let timer = null;
    const tick = async () => { try { await fn(); } catch (e) { console.warn("refresh failed", e); } };
    const start = () => { if (!timer) timer = setInterval(tick, ms); };
    const stop = () => { clearInterval(timer); timer = null; };
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stop(); else { tick(); start(); }
    });
    start();
    return { stop, now: tick };
  }

  /**
   * Re-fetch the current page every ms and swap in the fresh copy of `selector`.
   * Skips while a dialog is open or the user is typing inside the region.
   * after(newEl) runs after each swap (e.g. HSH.chart.render).
   */
  function liveRegion(selector, ms, after) {
    return autoRefresh(async () => {
      const cur = document.querySelector(selector);
      if (!cur || document.querySelector(".hsh-backdrop")) return;
      const active = document.activeElement;
      if (active && cur.contains(active) && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)) return;
      const res = await fetch(location.href, { headers: { "X-HSH-Partial": "1" } });
      if (!res.ok) return;
      const fresh = new DOMParser().parseFromString(await res.text(), "text/html").querySelector(selector);
      if (!fresh) return;
      cur.replaceWith(fresh);
      if (after) after(fresh);
    }, ms);
  }

  /** Fill [data-hsh-clock="time|date"] elements every few seconds. */
  function startClock() {
    const nodes = document.querySelectorAll("[data-hsh-clock]");
    if (!nodes.length) return;
    const update = () => {
      const now = new Date();
      nodes.forEach((n) => {
        n.textContent = n.dataset.hshClock === "date"
          ? now.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })
          : now.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
      });
    };
    update();
    setInterval(update, 5000);
  }

  window.HSH = Object.assign(window.HSH || {},
    { el, icon, api, toast, confirm, requestPin, protectedAction, autoRefresh, liveRegion, startClock, modal: openModal, KIT });
  document.addEventListener("DOMContentLoaded", startClock);
})();
