/* An open book: it flies off the shelf, turns to its cover, and its library card slides out.
   Everything on the card saves by itself. */
(function () {
  "use strict";
  const N = window.Nook, { el, toast, confirm } = window.HSH;
  const EASE = "cubic-bezier(.25,.85,.3,1)";

  N.open = (id, source) => {
    N.closePanel();
    let book = N.books.get(id), closing = false, reviewTimer = null, saving = Promise.resolve();

    /* ---------- The book itself: a box with a cover, a spine and page edges ---------- */
    const front = el("div", { class: "tome__front" }), spine = el("div", { class: "tome__spine" }, el("span"));
    const tome = el("div", { class: "tome" }, [front, spine, el("div", { class: "tome__back" })]);
    const stage = el("div", { class: "stage" }, tome);
    const changeCover = el("button", { type: "button", class: "quiet", text: "Change cover", onclick: () => coverTray() });
    const removeBtn = el("button", { type: "button", class: "quiet", text: "Remove", onclick: remove });

    /* ---------- The card ---------- */
    const field = (key, label, attrs) => {
      const n = el(key === "title" ? "textarea" : "input", { class: `card__${key}`, "aria-label": label, placeholder: label, autocomplete: "off", ...attrs });
      n.addEventListener("change", () => save({ [key]: n.value }).then((ok) => { if (!ok) fill(); }));
      n.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); n.blur(); } });
      return n;
    };
    const title = field("title", "Title", { rows: 1, maxlength: 300 }), author = field("author", "Author", { maxlength: 200 });
    const published = field("published", "Year", { inputmode: "numeric", maxlength: 4 }), pages = field("pages", "Pages", { inputmode: "numeric", maxlength: 5 });
    const grow = () => { title.style.height = "auto"; title.style.height = title.scrollHeight + "px"; };
    title.addEventListener("input", grow);
    const stamps = el("div", { class: "stamps" }), ask = el("div", { class: "ask" }), stars = N.stars(() => book.rating || 0, (v) => save({ rating: v || null }));
    const review = el("textarea", { class: "card__review", placeholder: "What did you think?", "aria-label": "Review", maxlength: 20000 });
    const status = el("span", { class: "card__saved", role: "status" });
    review.addEventListener("input", () => { status.textContent = ""; clearTimeout(reviewTimer); reviewTimer = setTimeout(saveReview, 900); });
    review.addEventListener("blur", saveReview);

    const card = el("div", { class: "card" }, [
      title, author,
      el("div", { class: "card__facts" }, [el("label", {}, ["Published ", published]), el("label", {}, [pages, " pages"])]),
      stamps, ask, stars.node, review, status,
    ]);
    const spread = el("div", { class: "spread" }, [el("div", { class: "spread__book" }, [stage, el("div", { class: "spread__tools" }, [changeCover, removeBtn])]), card]);
    const node = el("div", { class: "layer open", role: "dialog", "aria-modal": "true", "aria-label": book.title }, [
      spread, el("button", { type: "button", class: "pill open__close", text: "Put it back", onclick: () => close() }),
    ]);
    node.addEventListener("click", (e) => { if (e.target === node || e.target === spread) close(); });

    /* ---------- Saving ---------- */
    // One request at a time, so an older answer can never overwrite a newer one.
    function save(changes) {
      const run = async () => {
        try {
          book = N.put(await N.api(`api/books/${id}`, { method: "PATCH", body: changes }), { quiet: true });
          fill(); return true;
        } catch (e) { toast(e.message, "crit"); return false; }
      };
      saving = saving.then(run);
      return saving;
    }
    function saveReview() {
      clearTimeout(reviewTimer);
      if (review.value.trim() === book.review) return Promise.resolve(true);
      return save({ review: review.value }).then((ok) => { status.textContent = ok ? "Saved" : "Not saved"; return ok; });
    }
    // If the page goes away mid-sentence, send what's there.
    const leaving = () => {
      if (review.value.trim() === book.review) return;
      fetch(`${N.base}api/books/${id}`, { method: "PATCH", keepalive: true, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ review: review.value }) });
    };
    addEventListener("pagehide", leaving);

    /* ---------- Fill the card from the book ---------- */
    function fill() {
      N.paint(node, book);
      front.replaceChildren(N.cover(book));
      spine.firstChild.textContent = N.shortTitle(book.title);
      for (const [n, v] of [[title, book.title], [author, book.author], [published, book.published || ""], [pages, book.pages || ""]]) {
        if (document.activeElement !== n) n.value = v;
      }
      if (document.activeElement !== review && review.value.trim() !== book.review) review.value = book.review;
      grow();
      stars.show(book.rating || 0);
      stars.node.hidden = review.hidden = book.status === "want";
      stamps.replaceChildren(stamp("started"), stamp("finished"));
      drawAsk();
    }

    /* ---------- Date stamps ---------- */
    function stamp(key) {
      const value = book[key], unknown = key === "finished" && book.status === "finished" && !value;
      const name = key === "started" ? "Started" : "Finished";
      const n = el("button", { type: "button", class: `stamp stamp--${key}` + (value || unknown ? " is-set" : "") }, [
        el("span", { class: "stamp__name", text: name }),
        el("span", { class: "stamp__date", text: value ? N.niceDate(value) : unknown ? "some time ago" : "tap to stamp" }),
      ]);
      n.dataset.stamp = key;
      n.addEventListener("click", () => {
        // An empty stamp means "today". Anything else opens the date, so a date is never replaced by accident.
        if (!value && !unknown && book.status !== "finished") press(key, N.today()); else pickDate(n, key, value, unknown);
      });
      return n;
    }
    async function press(key, value, extra) {
      const wasFinished = book.status === "finished";
      if (!(await save({ [key]: value, ...extra }))) return;
      const n = stamps.querySelector(`[data-stamp=${key}]`);
      if (value && !N.calm.matches) n.animate([{ transform: "scale(1.5) rotate(-9deg)", opacity: 0 }, { transform: "scale(.95) rotate(-2deg)", opacity: 1, offset: 0.7 }, { transform: "scale(1) rotate(-2deg)" }], { duration: 320, easing: "ease-in" });
      n.focus({ preventScroll: true });
      if (!wasFinished && book.status === "finished") {
        const count = N.countInYear(book);
        toast(count ? `Book ${count} of ${book.finished.slice(0, 4)}` : "On the shelf");
      }
    }
    function pickDate(anchor, key, value, unknown) {
      const day = el("input", { type: "date", class: "panel__input", max: N.today(), value: value && value.length === 10 ? value : null, "aria-label": "Day" });
      const yr = el("input", { type: "number", class: "panel__input", min: 1900, max: new Date().getFullYear(), placeholder: "e.g. 2019", value: value && value.length === 4 ? value : null, "aria-label": "Year only" });
      const go = (v, extra) => { N.closePanel(); press(key, v, extra); };
      const set = () => { if (day.value && day.value !== value) go(day.value); else if (yr.value && yr.value !== value) go(yr.value); else N.closePanel(); };
      for (const n of [day, yr]) n.addEventListener("keydown", (e) => { if (e.key === "Enter") set(); });
      day.addEventListener("input", () => { yr.value = ""; }); yr.addEventListener("input", () => { day.value = ""; });
      N.panel(anchor, [
        el("label", { class: "panel__row" }, ["On", day]), el("label", { class: "panel__row" }, ["or just the year", yr]),
        el("div", { class: "panel__go" }, [
          key === "finished" && !unknown ? el("button", { type: "button", class: "quiet", text: "Can't remember", onclick: () => go(null, { status: "finished" }) }) : null,
          value || unknown ? el("button", { type: "button", class: "quiet", text: key === "finished" ? "Not finished" : "Clear", onclick: () => go(null, key === "finished" ? { status: book.started ? "reading" : "want" } : {}) }) : null,
          el("button", { type: "button", class: "pill pill--strong", text: "Set", onclick: set }),
        ]),
      ], key === "started" ? "When did you start?" : "When did you finish?");
    }

    /* ---------- Asking for it ---------- */
    function drawAsk() {
      ask.hidden = book.status !== "want";
      const line = (text, button, fn, strong) => {
        const b = el("button", { type: "button", class: "pill" + (strong ? " pill--strong" : ""), text: button });
        b.addEventListener("click", async () => {
          b.disabled = true;
          try { book = N.put(await N.api(`api/books/${id}/${fn}`, { method: "POST" }), { quiet: true }); fill(); toast(fn === "ready" ? "Ready to read" : "Asked for"); }
          catch (e) { b.disabled = false; toast(e.message, "crit"); }
        });
        ask.replaceChildren(el("p", { text }), b);
      };
      if (book.ready_at) ask.replaceChildren(el("p", { class: "ask__ready", text: "It's on the Nook, ready when you are." }));
      else if (book.requested_at) line(`Asked for on ${N.niceDate(book.requested_at.slice(0, 10))}.`, "It's on the Nook", "ready");
      else line("Want this one on your Nook?", "Ask for it", "request", true);
    }

    /* ---------- Covers ---------- */
    function coverTray() {
      const grid = el("div", { class: "tray__grid" }), note = el("p", { class: "find__note", role: "status", text: "Looking for covers…" });
      const file = el("input", { type: "file", accept: "image/*", hidden: true });
      const tray = el("div", { class: "layer sheet", role: "dialog", "aria-modal": "true", "aria-label": "Choose a cover" },
        el("div", { class: "sheet__box tray" }, [
          el("div", { class: "tray__top" }, [
            el("button", { type: "button", class: "pill pill--strong", text: "Use my own picture", onclick: () => file.click() }), file,
            book.cover ? el("button", { type: "button", class: "quiet", text: "No picture", onclick: () => use(() => N.api(`api/books/${id}/cover`, { method: "DELETE" })) }) : null,
            el("button", { type: "button", class: "quiet", text: "Cancel", onclick: () => done() }),
          ]), note, grid,
        ]));
      const shut = N.layer(tray, () => done());
      const paste = (e) => { const f = [...(e.clipboardData ? e.clipboardData.files : [])][0]; if (f) { e.preventDefault(); upload(f); } };
      const done = () => { document.removeEventListener("paste", paste); shut(); };
      tray.addEventListener("click", (e) => { if (e.target === tray) done(); });
      document.addEventListener("paste", paste);
      file.addEventListener("change", () => { if (file.files[0]) upload(file.files[0]); });
      tray.addEventListener("dragover", (e) => e.preventDefault());
      tray.addEventListener("drop", (e) => { e.preventDefault(); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });

      async function use(load) {
        tray.classList.add("is-busy");
        try { book = N.put(await load(), { quiet: true }); fill(); done(); }
        catch (e) { tray.classList.remove("is-busy"); toast(e.message, "crit"); }
      }
      function upload(f) {
        use(async () => {
          const form = new FormData(); form.append("file", f);
          const res = await fetch(`${N.base}api/books/${id}/cover`, { method: "POST", body: form });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.error || "That picture didn't upload.");
          return data;
        });
      }
      N.api(`api/books/${id}/covers`).then((ids) => {
        note.textContent = ids.length ? "" : "No covers found. Use your own picture, or paste one.";
        grid.replaceChildren(...ids.map((c, i) => el("button", {
          type: "button", class: "tray__cover", "aria-label": `Cover ${i + 1}`,
          onclick: () => use(() => N.api(`api/books/${id}/cover`, { body: { cover_id: c } })),
        }, el("img", { src: N.thumb(c), alt: "", loading: "lazy", referrerpolicy: "no-referrer" }))));
      }).catch((e) => { note.textContent = e.message; });
    }

    async function remove() {
      if (!(await confirm({ title: `Remove “${N.shortTitle(book.title)}”?`, text: "Its dates and review go with it. You can undo this for a few seconds.", okText: "Remove", danger: true }))) return;
      if (!(await saveReview())) return;
      try { await N.api(`api/books/${id}`, { method: "DELETE" }); } catch (e) { toast(e.message, "crit"); return; }
      shutLayer();
      N.books.delete(id); N.changed();
      N.undo("Removed", async () => N.put(await N.api(`api/books/${id}/restore`, { method: "POST" })));
    }

    /* ---------- Flying to and from the shelf ---------- */
    const release = N.layer(node, () => close());
    function shutLayer() { removeEventListener("pagehide", leaving); N.closePanel(); release(); }

    /** The transform that puts the open book exactly over its place on the shelf. */
    function pose(from) {
      const s = from.getBoundingClientRect(), t = stage.getBoundingClientRect();
      const dx = s.left + s.width / 2 - (t.left + t.width / 2), dy = s.top + s.height / 2 - (t.top + t.height / 2);
      if (from.classList.contains("spine")) {
        const k = s.height / t.height;
        tome.style.setProperty("--thick", s.width / k + "px");
        return `translate3d(${dx}px, ${dy}px, 0) scale(${k}) rotateY(90deg)`;
      }
      if (from.classList.contains("flat")) {
        const k = s.width / t.height;
        tome.style.setProperty("--thick", s.height / k + "px");
        return `translate3d(${dx}px, ${dy}px, 0) scale(${k}) rotateZ(-90deg) rotateY(90deg)`;
      }
      return `translate3d(${dx}px, ${dy}px, 0) scale(${s.width / t.width}) rotateY(0deg)`;
    }
    const visible = (n) => { if (!n || !n.isConnected) return false; const r = n.getBoundingClientRect(); return r.width > 0 && r.bottom > 0 && r.top < innerHeight; };

    fill();
    const move = !N.calm.matches && visible(source);
    if (move) {
      const start = pose(source);
      source.classList.add("is-out");
      node.classList.add("is-opening");
      tome.animate([{ transform: start }, { transform: "translate3d(0, 0, 0) scale(1) rotateY(0deg)" }], { duration: 680, easing: EASE })
        .finished.then(() => { node.classList.remove("is-opening"); source.classList.remove("is-out"); }).catch(() => {});
    }
    node.querySelector(".open__close").focus({ preventScroll: true });

    async function close() {
      if (closing) return;
      closing = true;
      if (document.activeElement && node.contains(document.activeElement)) document.activeElement.blur();  // commits an edited line
      await saving;
      if (!(await saveReview())) { closing = false; return; }   // keep the words on screen if they didn't save
      N.closePanel();
      const home = N.home && N.home(id);
      if (home && !visible(home) && !N.calm.matches) home.scrollIntoView({ block: "center" });
      if (!N.calm.matches && visible(home)) {
        home.classList.add("is-out");
        node.classList.add("is-closing");
        try { await tome.animate([{ transform: "translate3d(0, 0, 0) scale(1) rotateY(0deg)" }, { transform: pose(home) }], { duration: 520, easing: "cubic-bezier(.4,0,.2,1)", fill: "forwards" }).finished; } catch (e) { /* interrupted */ }
        home.classList.remove("is-out");
      }
      shutLayer();
      if (home) home.focus({ preventScroll: true });
    }
  };
})();
