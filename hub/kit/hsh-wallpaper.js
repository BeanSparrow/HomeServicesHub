/* ==========================================================================
   Home Services Hub — wallpapers (served by the hub at /kit/hsh-wallpaper.js)
   Loaded automatically by hsh.js, except on pages with <html data-scene="own">. Needs theme.js.
   Exposes HSH.wallpaper.

   Each wallpaper is ONE file in /kit/wallpapers/<id>.js that calls:

     HSH.wallpaper.register({
       id: "geometric",              // must match the file name: [a-z0-9-]
       name: "Geometric",            // shown in the picker
       description: "…",
       animated: true,               // false = drawn once per resize
       init(w, h, prevState) { return state; },          // optional, on start and resize
       draw(ctx, w, h, t, state, first) { … },           // t = seconds; first = right after a resize
     });

   The manager handles the canvas, devicePixelRatio (capped), resizing, a frame-rate cap,
   pausing in hidden tabs, and prefers-reduced-motion (one still frame).

   The choice is per device (localStorage "hsh.appearance" = {wallpaper, opacity}).
   Devices that haven't chosen use the hub default from GET /api/appearance.
   ========================================================================== */
(function () {
  "use strict";
  const HSH = (window.HSH = window.HSH || {});
  const KEY = "hsh.appearance";
  const DEFAULT_KEY = "hsh.appearance.default";
  const KIT = HSH.KIT || "/kit";
  const API = KIT.replace(/\/kit$/, "") + "/api/appearance";
  const ID_RE = /^[a-z0-9-]{1,32}$/;
  const PLAIN = { id: "plain", name: "Plain", description: "The standard background." };
  const FALLBACK = { wallpaper: "plain", opacity: 0.6 };

  const registry = {};
  const waiting = {};
  let background = null;   // { id, stop }

  /* ---------- registry and loading ---------- */

  function register(def) {
    if (!def || !ID_RE.test(def.id || "") || typeof def.draw !== "function") return;
    registry[def.id] = def;
    (waiting[def.id] || []).forEach((resolve) => resolve(def));
    delete waiting[def.id];
  }

  function load(id) {
    if (registry[id]) return Promise.resolve(registry[id]);
    if (!ID_RE.test(id)) return Promise.reject(new Error("bad wallpaper id"));
    return new Promise((resolve, reject) => {
      const first = !waiting[id];
      (waiting[id] = waiting[id] || []).push(resolve);
      if (!first) return;
      const s = document.createElement("script");
      s.src = `${KIT}/wallpapers/${id}.js`;
      s.onerror = () => { delete waiting[id]; reject(new Error(`wallpaper ${id} not found`)); };
      document.head.append(s);
    });
  }

  /* ---------- renderer ---------- */

  function run(def, canvas, { fps = 30, maxDpr = 1.5 } = {}) {
    const ctx = canvas.getContext("2d");
    const still = !def.animated || matchMedia("(prefers-reduced-motion: reduce)").matches;
    const t0 = performance.now();
    let w = 1, h = 1, state, raf = 0, last = 0, stopped = false;

    const draw = (now, first) => {
      try { def.draw(ctx, w, h, (now - t0) / 1000, state, first); }
      catch (e) { console.warn("wallpaper draw failed", e); stop(); }
    };
    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, maxDpr);
      const r = canvas.getBoundingClientRect();
      w = Math.max(1, r.width); h = Math.max(1, r.height);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      state = def.init ? def.init(w, h, state) : state;
      draw(performance.now(), true);
    };
    const frame = (now) => {
      if (stopped) return;
      raf = requestAnimationFrame(frame);
      if (now - last < 1000 / fps - 2) return;   // frame-rate cap (rAF already pauses in hidden tabs)
      last = now;
      draw(now, false);
    };
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    resize();
    if (!still) raf = requestAnimationFrame(frame);
    function stop() { stopped = true; cancelAnimationFrame(raf); ro.disconnect(); }
    return stop;
  }

  /* ---------- settings ---------- */

  function stored() {
    try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch (_) { return null; }
  }

  async function hubInfo() {
    try {
      const cached = JSON.parse(sessionStorage.getItem(DEFAULT_KEY) || "null");
      if (cached) return cached;
    } catch (_) { /* ignore */ }
    try {
      const res = await fetch(API, { headers: { Accept: "application/json" } });
      if (!res.ok) throw new Error(res.status);
      const info = await res.json();
      try { sessionStorage.setItem(DEFAULT_KEY, JSON.stringify(info)); } catch (_) { /* ignore */ }
      return info;
    } catch (_) {
      return { default: FALLBACK, wallpapers: [] };
    }
  }

  async function current() {
    const mine = stored();
    if (mine && mine.wallpaper) return { ...FALLBACK, ...mine };
    const info = await hubInfo();
    return { ...FALLBACK, ...(info.default || {}) };
  }

  function setOpacity(opacity) {
    document.documentElement.style.setProperty("--hsh-panel-alpha", String(opacity));
  }

  async function apply(a) {
    setOpacity(a.opacity);
    if (background && background.id !== a.wallpaper) { background.stop(); background.canvas.remove(); background = null; }
    if (a.wallpaper === "plain") { HSH.theme.wall(false); return; }
    if (background) return;   // already showing this one
    let def;
    try { def = await load(a.wallpaper); } catch (e) { HSH.theme.wall(false); return; }
    HSH.theme.wall(true, a.opacity);
    const canvas = document.createElement("canvas");
    canvas.className = "hsh-wallpaper";
    canvas.setAttribute("aria-hidden", "true");
    document.body.prepend(canvas);
    background = { id: a.wallpaper, canvas, stop: run(def, canvas) };
  }

  function save(a) {
    try { localStorage.setItem(KEY, JSON.stringify({ wallpaper: a.wallpaper, opacity: a.opacity })); } catch (_) { /* ignore */ }
    return apply(a);
  }

  /* ---------- picker ---------- */

  async function openPicker() {
    const el = HSH.el;
    const info = await hubInfo();
    const ids = (info.wallpapers || []).filter((id) => ID_RE.test(id) && id !== "plain");
    const defs = (await Promise.allSettled(ids.map(load))).filter((r) => r.status === "fulfilled").map((r) => r.value);
    const cur = await current();
    const previews = [];
    let m;

    const options = [PLAIN, ...defs].map((def) => {
      const preview = def === PLAIN
        ? el("span", { class: "hsh-wp-preview hsh-wp-preview--plain" })
        : el("canvas", { class: "hsh-wp-preview", "aria-hidden": "true" });
      const btn = el("button", { class: "hsh-wp-option", type: "button", "aria-pressed": String(def.id === cur.wallpaper),
        onclick: () => {
          cur.wallpaper = def.id;
          options.forEach((o) => o.setAttribute("aria-pressed", String(o === btn)));
          save(cur);
        } }, [
        preview,
        el("span", { class: "hsh-wp-option__name", text: def.name }),
        def.description ? el("span", { class: "hsh-wp-option__desc", text: def.description }) : null,
      ]);
      if (def !== PLAIN) previews.push([def, preview]);
      return btn;
    });

    const pct = (o) => Math.round((1 - o) * 100);
    const label = el("span", { class: "hsh-wp-slider__value", text: `${pct(cur.opacity)}%` });
    let saveTimer;
    const slider = el("input", {
      class: "hsh-wp-slider__input", type: "range", min: "10", max: "85", step: "5", value: String(pct(cur.opacity)),
      "aria-label": "Panel transparency",
      oninput: (e) => {
        cur.opacity = 1 - Number(e.target.value) / 100;
        label.textContent = `${e.target.value}%`;
        setOpacity(cur.opacity);
        clearTimeout(saveTimer);
        saveTimer = setTimeout(() => save(cur), 250);
      },
    });

    const close = () => {
      document.removeEventListener("keydown", onKey);
      previews.forEach((p) => p.stop && p.stop());
      m.close();
    };
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); close(); } };

    m = HSH.modal([
      el("h2", { text: "Wallpaper" }),
      el("p", { class: "hsh-muted", text: "Saved on this device only." }),
      el("div", { class: "hsh-wp-grid" }, options),
      el("label", { class: "hsh-wp-slider" }, [
        el("span", { text: "Panel transparency" }), slider, label,
      ]),
      el("div", { class: "hsh-modal__actions" }, [
        el("button", { class: "hsh-btn hsh-btn--primary", type: "button", text: "Done", onclick: close }),
      ]),
    ], close);
    m.modal.classList.add("hsh-wp-picker");
    document.addEventListener("keydown", onKey);
    // Live previews (animated at a low frame rate while the picker is open).
    previews.forEach((p) => { p.stop = run(p[0], p[1], { fps: 20, maxDpr: 1 }); });
  }

  HSH.wallpaper = { register, load, run, apply, save, current, openPicker };

  const boot = async () => apply(await current());
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
