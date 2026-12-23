/* The room: reading now, the up-next pile, the lamp, and shelves that rearrange themselves. */
(function () {
  "use strict";
  const N = window.Nook, { el, autoRefresh } = window.HSH;
  const $ = (id) => document.getElementById(id);
  const shelvesEl = $("shelves"), arrangeEl = $("arrange");

  /* ---------- How the shelf is arranged ---------- */
  const year = (s) => (s ? s.slice(0, 4) : null);
  const letter = (s) => { const c = (s || "").normalize("NFD")[0] || ""; return /[a-z]/i.test(c) ? c.toUpperCase() : "#"; };
  const hsl = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
    if (!d) return [0, 0, l];
    const h = max === r ? ((g - b) / d + 6) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [h * 60, d / (1 - Math.abs(2 * l - 1)), l];
  };
  // value: sort key (null always goes last). label: the tag on the shelf edge where a group starts.
  const SORTS = {
    read: { name: "date read", dir: -1, words: ["oldest first", "newest first"], value: (b) => b.finished || b.started, label: (b) => year(b.finished || b.started) || "Sometime" },
    title: { name: "title", dir: 1, words: ["A to Z", "Z to A"], value: (b) => b.title_key, label: (b) => letter(b.title_key) },
    author: { name: "author", dir: 1, words: ["A to Z", "Z to A"], value: (b) => b.author_key || null, label: (b) => letter(b.author_key) },
    published: { name: "date published", dir: -1, words: ["oldest first", "newest first"], value: (b) => b.published, label: (b) => (b.published ? Math.floor(b.published / 10) * 10 + "s" : "Unknown") },
    rating: { name: "stars", dir: -1, words: ["fewest first", "most first"], value: (b) => b.rating, label: (b) => (b.rating ? b.rating + " ★" : "Unrated") },
    pages: { name: "length", dir: -1, words: ["shortest first", "longest first"], value: (b) => b.pages, label: () => null },
    colour: {
      name: "color", dir: 1, words: ["as a rainbow", "as a rainbow, reversed"], label: () => null,
      value: (b) => { const [h, s, l] = hsl(b.spine); return s < 0.14 ? 1000 + l : (h + 20) % 360 + l / 10; },
    },
  };
  const SCOPES = {
    finished: { name: "Books read", has: (b) => b.status === "finished" },
    want: { name: "Books up next", has: (b) => b.status === "want" },
    all: { name: "All books", has: () => true },
  };
  const VIEWS = { spines: "spines", covers: "covers" };
  const saved = (() => { try { return JSON.parse(localStorage.getItem("nook-shelf")) || {}; } catch (e) { return {}; } })();
  const state = {
    sort: SORTS[saved.sort] ? saved.sort : "read",
    dir: saved.dir === 1 || saved.dir === -1 ? saved.dir : -1,
    view: VIEWS[saved.view] ? saved.view : "spines",
    scope: "finished",
  };

  function arrange(change) {
    if (change.sort && change.sort !== state.sort) change.dir = SORTS[change.sort].dir;
    Object.assign(state, change);
    try { localStorage.setItem("nook-shelf", JSON.stringify({ sort: state.sort, dir: state.dir, view: state.view })); } catch (e) { /* storage off */ }
    drawArrange(); drawShelves(true);
  }

  function choice(key, text, options, label) {
    const b = el("button", { type: "button", class: "word", "data-word": key, "aria-haspopup": "dialog", text });
    b.addEventListener("click", () => {
      N.panel(b, el("div", { class: "panel__list" }, Object.entries(options).map(([v, name]) =>
        el("button", {
          type: "button", text: name, "aria-pressed": String(state[key] === v),
          onclick: () => { N.closePanel(); arrange({ [key]: v }); const w = arrangeEl.querySelector(`[data-word=${key}]`); if (w) w.focus({ preventScroll: true }); },
        }))), label);
    });
    return b;
  }

  /** The controls are one sentence: tap any underlined word to change it. */
  function drawArrange() {
    const s = SORTS[state.sort], names = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, v.name]));
    arrangeEl.replaceChildren(
      choice("scope", SCOPES[state.scope].name, names(SCOPES), "Which books"), " by ",
      choice("sort", s.name, names(SORTS), "Arrange by"), ", ",
      el("button", { type: "button", class: "word", text: s.words[state.dir === 1 ? 0 : 1], onclick: () => { arrange({ dir: -state.dir }); arrangeEl.querySelectorAll(".word")[2].focus({ preventScroll: true }); } }),
      ", as ", choice("view", state.view, VIEWS, "Show as"));
  }

  function sorted() {
    const s = SORTS[state.sort];
    return [...N.books.values()].filter(SCOPES[state.scope].has)
      .map((b) => ({ b, v: s.value(b) }))
      .sort((x, y) => {
        if (x.v == null || y.v == null) return (x.v == null) - (y.v == null) || x.b.title_key.localeCompare(y.b.title_key);
        const c = typeof x.v === "string" ? x.v.localeCompare(y.v) : x.v - y.v;
        return c * state.dir || x.b.title_key.localeCompare(y.b.title_key);
      })
      .map((x) => x.b);
  }

  /* ---------- Books on the shelf ---------- */
  const tall = () => (innerWidth < 700 ? 176 : 214);
  const describe = N.describe;

  function bookNode(b) {
    const H = tall();
    let made;
    if (state.view === "covers") {
      const w = Math.round(H * 0.66);
      const node = N.paint(el("button", { type: "button", class: "book face", "aria-label": describe(b), style: `width:${w}px;height:${H}px` }, N.cover(b)), b);
      made = { node, w, h: H };
    } else made = N.spine(b, H);
    made.node.dataset.id = b.id;
    made.node.addEventListener("click", () => N.open(b.id, made.node));
    return made;
  }

  function slotNode() {
    const n = el("button", { type: "button", class: "book slot", "aria-label": "Add a book" }, el("span", { text: "+" }));
    n.dataset.id = "slot";
    n.style.width = "56px"; n.style.height = Math.round(tall() * 0.9) + "px";
    n.addEventListener("click", () => N.find());
    return { node: n, w: 56, h: 0 };
  }

  function drawShelves(animate) {
    const before = new Map();
    if (animate && !N.calm.matches) {
      shelvesEl.querySelectorAll(".book").forEach((n) => before.set(n.dataset.id, n.getBoundingClientRect()));
    }
    const books = sorted(), s = SORTS[state.sort], gap = state.view === "covers" ? 18 : 3;
    const inset = innerWidth < 700 ? 14 : 34, avail = shelvesEl.clientWidth - inset * 2;
    const rows = [];
    let row = null, last = null;
    const startRow = () => { row = { items: [], tags: [], x: 0 }; rows.push(row); };
    startRow();
    const place = (item, tag, extra) => {
      let lead = row.items.length ? gap + extra : 0;
      if (row.items.length && row.x + lead + item.w > avail) { startRow(); lead = 0; }
      item.node.style.marginLeft = lead + "px";
      if (tag) row.tags.push({ text: tag, x: row.x + lead });
      row.x += lead + item.w;
      row.items.push(item);
    };
    place(slotNode(), null, 0);
    for (const b of books) {
      const tag = s.label(b), starts = tag !== null && tag !== last;
      place(bookNode(b), starts ? tag : null, starts || last === null ? 14 : 0);
      last = tag === null ? "" : tag;
    }
    // The last book leans on its neighbour when there's room for it.
    const end = row.items[row.items.length - 1], prev = row.items[row.items.length - 2];
    if (state.view === "spines" && row.items.length > 3 && prev.h && avail - row.x > 60) {
      const lean = 6, shift = Math.min(end.h, prev.h) * Math.tan((lean * Math.PI) / 180);
      end.node.style.marginLeft = shift + gap + "px";
      end.node.style.setProperty("--lean", `-${lean}deg`);
    }
    while (rows.length < 2) startRow();   // a second shelf, ready to fill
    shelvesEl.replaceChildren(...rows.map((r) => el("div", { class: "row" }, [
      el("div", { class: "row__books", style: `padding:0 ${inset}px;min-height:${tall()}px` }, r.items.map((i) => i.node)),
      el("div", { class: "board" }, r.tags.map((t) => el("span", { class: "tag", style: `left:${inset + t.x}px`, text: t.text }))),
    ])));
    if (!books.length) {
      shelvesEl.querySelector(".row__books").append(el("p", { class: "bare" }, state.scope === "want"
        ? "Nothing waiting. Add a book to the pile." : N.books.size ? "Nothing finished yet. The first one goes here." : "An empty shelf. Tap the space to add the first book."));
    }
    if (before.size) glide(before);
  }

  /** Slide every visible book from where it was to where it belongs now. */
  function glide(before) {
    let n = 0;
    const seen = (r) => r.bottom > -40 && r.top < innerHeight + 40;
    shelvesEl.querySelectorAll(".book").forEach((node) => {
      const a = before.get(node.dataset.id), z = node.getBoundingClientRect();
      const lean = node.style.getPropertyValue("--lean") ? ` rotate(${node.style.getPropertyValue("--lean")})` : "";
      if (!a) {
        if (seen(z)) node.animate([{ opacity: 0, transform: "translateY(-26px)" + lean }, { opacity: 1, transform: "none" + lean }].map((k) => ({ ...k, transform: k.transform.replace("none ", "") })), { duration: 380, easing: "cubic-bezier(.2,.8,.3,1)" });
        return;
      }
      if (!seen(a) && !seen(z)) return;
      const dx = a.left - z.left, dy = a.top - z.top;
      if (Math.abs(dx) + Math.abs(dy) < 1) return;
      node.animate([{ transform: `translate(${dx}px, ${dy}px)${lean}` }, { transform: `translate(0, 0)${lean}` }],
        { duration: 620, delay: Math.min(n++ * 7, 260), easing: "cubic-bezier(.3,.9,.3,1)", fill: "backwards" });
    });
  }

  /* ---------- The stand: reading now, pile, tally ---------- */
  function drawTally() {
    const read = [...N.books.values()].filter((b) => b.status === "finished");
    const y = String(new Date().getFullYear()), now = read.filter((b) => year(b.finished) === y).length;
    const pages = read.reduce((t, b) => t + (b.pages || 0), 0);
    if (!read.length) { $("tally").replaceChildren("Every book tells a story. ", el("strong", { text: "This shelf tells yours." })); return; }
    $("tally").replaceChildren(el("strong", { text: N.plural(read.length, "book") }), " read",
      now ? `, ${now === read.length ? "all" : now} of them this year` : "", pages ? `. That's ${N.plural(pages, "page")}.` : ".");
  }

  function drawNow() {
    const reading = [...N.books.values()].filter((b) => b.status === "reading")
      .sort((a, b) => (b.started || "").localeCompare(a.started || "") || b.id - a.id);
    const first = reading[0];
    const device = el("button", { type: "button", class: "reader", "aria-label": first ? `Reading now: ${describe(first)}` : "Nothing open. Look up a book" });
    if (first) {
      const days = first.started ? N.daysSince(first.started) : null;
      device.dataset.id = first.id;
      device.append(el("span", { class: "reader__screen" }, [N.cover(first), el("span", { class: "reader__bar", text: days === null || days < 0 ? "Reading now" : `Day ${days + 1}` })]));
      device.addEventListener("click", () => N.open(first.id, device.querySelector(".cover")));
    } else {
      device.append(el("span", { class: "reader__screen reader__screen--idle" }, el("span", { text: "What are you reading?" })));
      device.addEventListener("click", () => N.find());
    }
    $("now").replaceChildren(device, ...reading.slice(1, 3).map((b) => {
      const n = el("button", { type: "button", class: "also", "aria-label": `Also reading: ${describe(b)}` }, N.cover(b));
      n.dataset.id = b.id;
      n.addEventListener("click", () => N.open(b.id, n));
      return n;
    }));
  }

  function drawPile() {
    const want = [...N.books.values()].filter((b) => b.status === "want").sort((a, b) => !!b.ready_at - !!a.ready_at || b.id - a.id);
    const shown = want.slice(0, 4);
    $("pile").hidden = !want.length;
    $("pile").replaceChildren(
      el("button", { type: "button", class: "pile__label", text: want.length > shown.length ? `Up next, and ${want.length - shown.length} more` : "Up next",
        onclick: () => { arrange({ scope: "want" }); arrangeEl.scrollIntoView({ behavior: N.calm.matches ? "auto" : "smooth" }); } }),
      ...shown.map((b) => {
        const n = N.paint(el("button", { type: "button", class: "flat", "aria-label": `Up next: ${describe(b)}${b.ready_at ? ", on the Nook" : b.requested_at ? ", asked for" : ""}` }, [
          el("span", { class: "flat__title", text: N.shortTitle(b.title) }),
          b.ready_at ? el("span", { class: "flat__note", text: "Ready" }) : b.requested_at ? el("span", { class: "flat__note", text: "Asked" }) : null,
        ]), b);
        n.dataset.id = b.id;
        n.style.width = 88 + (N.hash(b) % 13) + "%";
        n.style.marginLeft = (N.hash(b) >> 4) % 7 + "%";
        n.addEventListener("click", () => N.open(b.id, n));
        return n;
      }));
  }

  function lampState() { $("lamp").setAttribute("aria-pressed", String(document.documentElement.dataset.light === "evening")); }
  $("lamp").addEventListener("click", () => {
    const next = document.documentElement.dataset.light === "evening" ? "day" : "evening";
    document.documentElement.dataset.light = next;
    try { localStorage.setItem("nook-light", next); } catch (e) { /* storage off */ }
    lampState();
  });

  /** Where a book sits right now, so an open book can fly home to it. */
  N.home = (id) => {
    const on = (root) => root.querySelector(`[data-id="${id}"]`);
    const n = on(shelvesEl) || on($("now")) || on($("pile"));
    return n && n.classList.contains("reader") ? n.querySelector(".cover") : n;
  };

  function draw(why) { drawTally(); drawNow(); drawPile(); drawShelves(!N.layerOpen() && !why.quiet); }
  N.onChange(draw);
  lampState(); drawArrange(); draw({ quiet: true });

  let width = shelvesEl.clientWidth;
  new ResizeObserver(() => { if (shelvesEl.clientWidth !== width) { width = shelvesEl.clientWidth; drawShelves(false); } }).observe(shelvesEl);

  // Pick up books added elsewhere (another screen, or Claude).
  autoRefresh(async () => {
    if (N.layerOpen() || document.querySelector(".panel")) return;
    const fresh = await N.api("api/books");
    if (N.layerOpen() || JSON.stringify(fresh) === JSON.stringify([...N.books.values()].sort((a, b) => a.id - b.id))) return;
    N.books.clear(); fresh.forEach((b) => N.books.set(b.id, b)); N.changed();
  }, 60000);

  function fromHash() {
    const id = Number((location.hash.match(/^#book-(\d+)$/) || [])[1]);
    if (!id) return;
    history.replaceState(null, "", location.pathname);
    if (N.books.has(id) && !N.layerOpen()) N.open(id, N.home(id));
  }
  addEventListener("hashchange", fromHash);
  fromHash();
})();
