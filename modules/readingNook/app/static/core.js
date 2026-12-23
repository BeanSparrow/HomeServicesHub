/* Reading Nook — shared state and small helpers. Exposes window.Nook.
   All book text goes through textContent (HSH.el "text"), never innerHTML. */
(function () {
  "use strict";
  const { el, api, toast } = window.HSH;
  const base = document.body.dataset.base;
  const books = new Map(JSON.parse(document.getElementById("books-data").textContent).map((b) => [b.id, b]));
  const listeners = [];

  const N = window.Nook = {
    base, books,
    calm: matchMedia("(prefers-reduced-motion: reduce)"),
    onChange: (fn) => listeners.push(fn),
    changed: (why) => listeners.forEach((fn) => fn(why || {})),
    put(book, why) { books.set(book.id, book); N.changed(why); return book; },
    api: (path, opts) => api(base + path, opts),
  };

  /* ---------- Dates: "2026-12-25", "2026-12" or "2026" ---------- */
  N.today = () => {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  };
  N.niceDate = (s) => {
    const [y, m, d] = s.split("-").map(Number);
    if (!m) return String(y);
    return new Date(y, m - 1, d || 1).toLocaleDateString(undefined, d ? { day: "numeric", month: "short", year: "numeric" } : { month: "long", year: "numeric" });
  };
  N.daysSince = (s) => {
    const [y, m, d] = s.split("-").map(Number);
    if (!d) return null;
    const now = new Date();
    return Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(y, m - 1, d)) / 864e5);
  };
  N.plural = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many || one + "s"}`;

  /* ---------- Look of a book ---------- */
  N.hash = (b) => { let h = 7; for (const c of b.title + b.author) h = (h * 31 + c.charCodeAt(0)) >>> 0; return h; };
  N.shortTitle = (t) => { const s = t.split(/\s*[:(]\s*/)[0]; return s.length >= 3 ? s : t; };
  N.lastName = (a) => {
    const w = a.split(",")[0].trim().split(/\s+/);
    while (w.length > 1 && /^(jr|sr|ii|iii|iv)\.?$/i.test(w[w.length - 1])) w.pop();
    let i = w.length - 1;
    while (i > 1 && /^(de|da|di|du|del|der|den|la|le|van|von|st\.?)$/i.test(w[i - 1])) i--;
    return w.slice(Math.max(i, 0)).join(" ");
  };
  N.paint = (node, b) => {
    node.style.setProperty("--c", b.spine); node.style.setProperty("--i", b.ink); node.style.setProperty("--a", b.accent);
    return node;
  };
  /** The front cover: the stored picture, or one drawn from the title. */
  N.cover = (b) => {
    if (b.cover) {
      return N.paint(el("span", { class: "cover" }, el("img", { src: `${base}covers/${b.cover}`, alt: "", loading: "lazy", draggable: "false" })), b);
    }
    return N.paint(el("span", { class: "cover cover--drawn" }, [
      el("span", { class: "cover__title", text: N.shortTitle(b.title) }),
      el("span", { class: "cover__author", text: b.author }),
    ]), b);
  };
  N.describe = (b) => `${b.title}${b.author ? " by " + b.author : ""}${b.rating ? `, ${b.rating} stars` : ""}`;
  /** A spine for a shelf of height H: wider for longer books, colored from the cover. Returns {node, w, h}. */
  N.spine = (b, H) => {
    const seed = N.hash(b), pages = Math.min(Math.max(b.pages || 320, 120), 900);
    const w = Math.round(40 + ((pages - 120) / 780) * 34), h = Math.round(H * (0.84 + (seed % 17) / 100));
    const title = N.shortTitle(b.title), last = N.lastName(b.author);
    const room = h - 48 - Math.min(last.length * 6.6, 78) - (b.rating === 5 ? 20 : 0);
    const one = (room * 1.8) / title.length;                                    // largest size that fits on one line
    const font = one >= 13.5 ? Math.min(19, w * 0.42, one) : Math.max(11.5, Math.min(14.5, w * 0.3, one * 1.7));   // else two lines
    const node = el("button", { type: "button", class: `book spine spine--${seed % 5}`, "aria-label": N.describe(b), style: `width:${w}px;height:${h}px` }, [
      b.rating === 5 ? el("span", { class: "spine__star", text: "★" }) : null,
      el("span", { class: "spine__title", text: title, style: `font-size:${font.toFixed(1)}px` }),
      el("span", { class: "spine__author", text: last }),
    ]);
    return { node: N.paint(node, b), w, h };
  };
  /** Stars to tap: left half of a star for a half, the same spot again to clear. get() = current value, set(v) saves. */
  N.stars = (get, set) => {
    const n = el("div", { class: "stars", role: "slider", tabindex: "0", "aria-label": "Rating", "aria-valuemin": "0", "aria-valuemax": "5" });
    for (let i = 1; i <= 5; i++) n.append(el("span", { class: "star", "aria-hidden": "true" }, [el("i", { text: "★" }), el("b", { text: "★" })]));
    const show = (v) => {
      [...n.children].forEach((s, i) => s.style.setProperty("--fill", Math.max(0, Math.min(1, v - i)) * 100 + "%"));
      n.setAttribute("aria-valuenow", v); n.setAttribute("aria-valuetext", v ? `${v} stars` : "Not rated");
    };
    const at = (e) => {
      const r = n.getBoundingClientRect(), v = Math.ceil(((e.clientX - r.left) / r.width) * 10) / 2;
      return Math.max(0.5, Math.min(5, v));
    };
    const pick = (v) => { show(v); set(v); };
    n.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse") show(at(e)); });
    n.addEventListener("pointerleave", () => show(get()));
    n.addEventListener("click", (e) => { const v = at(e); pick(v === get() ? 0 : v); });
    n.addEventListener("keydown", (e) => {
      const step = { ArrowRight: 0.5, ArrowUp: 0.5, ArrowLeft: -0.5, ArrowDown: -0.5 }[e.key];
      if (step) { e.preventDefault(); pick(Math.max(0, Math.min(5, get() + step))); }
    });
    show(get());
    return { node: n, show };
  };
  N.thumb = (id, size) => `https://covers.openlibrary.org/b/id/${id}-${size || "M"}.jpg`;

  /* ---------- Small floating panel anchored to a control ---------- */
  let closePanel = null;
  N.closePanel = () => { if (closePanel) closePanel(); };
  N.panel = (anchor, content, label) => {
    N.closePanel();
    const box = el("div", { class: "panel", role: "dialog", "aria-label": label, tabindex: "-1" }, content);
    document.body.append(box);
    const a = anchor.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = Math.max(12, Math.min(a.left + a.width / 2 - w / 2, innerWidth - w - 12)) + "px";
    box.style.top = (a.bottom + h + 16 < innerHeight ? a.bottom + 8 : Math.max(12, a.top - h - 8)) + "px";
    const away = (e) => { if (!box.contains(e.target) && !anchor.contains(e.target)) closePanel(); };
    const key = (e) => { if (e.key === "Escape") { e.stopPropagation(); closePanel(); } };
    closePanel = () => {
      const inside = box.contains(document.activeElement);
      document.removeEventListener("pointerdown", away, true); document.removeEventListener("keydown", key, true);
      box.remove(); closePanel = null;
      if (inside && anchor.isConnected) anchor.focus({ preventScroll: true });
    };
    document.addEventListener("pointerdown", away, true); document.addEventListener("keydown", key, true);
    (box.querySelector("[aria-pressed=true], button, input") || box).focus({ preventScroll: true });
    return box;
  };

  /* ---------- Full-screen layer (search, open book). Only the top one is usable. ---------- */
  const layers = [];
  N.layer = (node, onEscape) => {
    const opener = document.activeElement;
    const below = layers.length ? layers[layers.length - 1].node : document.getElementById("room");
    below.inert = true;
    document.body.append(node);
    document.documentElement.classList.add("has-layer");
    const entry = { node, onEscape };
    layers.push(entry);
    return () => {
      layers.splice(layers.indexOf(entry), 1);
      node.remove(); below.inert = false;
      if (!layers.length) document.documentElement.classList.remove("has-layer");
      if (opener && opener.isConnected) opener.focus({ preventScroll: true });
    };
  };
  N.layerOpen = () => layers.length > 0;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && layers.length && !document.querySelector(".hsh-backdrop")) layers[layers.length - 1].onEscape();
  });

  /* ---------- Undo message ---------- */
  N.undo = (text, fn) => {
    document.querySelectorAll(".undo").forEach((n) => n.remove());
    const bar = el("div", { class: "undo", role: "status" }, [
      el("span", { text }),
      el("button", { type: "button", text: "Undo", onclick: async () => { bar.remove(); try { await fn(); } catch (e) { toast(e.message, "crit"); } } }),
    ]);
    document.body.append(bar);
    setTimeout(() => bar.remove(), 9000);
  };

  /** Books finished in the same year as `b`, for "Book 12 of 2026". */
  N.countInYear = (b) => {
    const y = (b.finished || "").slice(0, 4);
    return y ? [...books.values()].filter((x) => x.status === "finished" && (x.finished || "").startsWith(y)).length : 0;
  };
})();
