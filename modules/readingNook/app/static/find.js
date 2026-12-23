/* Look up a book: the shelf first, then Open Library. One tap on a cover, one tap on where it goes. */
(function () {
  "use strict";
  const N = window.Nook, { el, toast } = window.HSH;

  const PLACES = [
    { text: "Reading it now", body: () => ({ status: "reading", started: N.today() }), done: "Enjoy it" },
    { text: "Just finished", body: () => ({ status: "finished", finished: N.today() }), done: "On the shelf" },
    { text: "Read it before", body: () => ({ status: "finished" }), done: "On the shelf" },
    { text: "Up next", body: () => ({ status: "want" }), done: "Added to the pile" },
    { text: "Ask for it", body: () => ({ status: "want" }), done: "Asked for", ask: true },
  ];

  N.find = () => {
    let turn = 0, timer = null;
    const input = el("input", { class: "find__input", type: "search", placeholder: "Title or author", "aria-label": "Title or author", autocomplete: "off", spellcheck: "false", enterkeyhint: "search" });
    const mine = el("div", { class: "find__mine" }), out = el("div", { class: "find__results" }), note = el("p", { class: "find__note", role: "status" });
    const node = el("div", { class: "layer find", role: "dialog", "aria-modal": "true", "aria-label": "Look up a book" }, [
      el("div", { class: "find__top" }, [input, el("button", { type: "button", class: "pill", text: "Done", onclick: () => close() })]),
      mine, note, out,
    ]);
    const close = N.layer(node, () => close());
    input.focus();

    function own(q) {
      const hits = q ? [...N.books.values()].filter((b) => `${b.title} ${b.author}`.toLowerCase().includes(q.toLowerCase())).slice(0, 6) : [];
      mine.replaceChildren(...hits.map((b) => {
        const n = el("button", { type: "button", class: "mine" }, [N.cover(b), el("span", {}, [el("strong", { text: b.title }), el("small", { text: "Already in the nook" })])]);
        n.addEventListener("click", () => {
          if (N.home) { close(); N.open(b.id, N.home(b.id)); } else location.href = `${N.base}#book-${b.id}`;
        });
        return n;
      }));
    }

    function byHand(q) {
      return el("button", { type: "button", class: "result result--hand", onclick: () => sheet({ title: q, author: "", byHand: true }) }, [
        el("span", { class: "cover cover--blank" }, el("span", { text: "+" })), el("span", { class: "result__title", text: "Not here? Add it yourself" })]);
    }

    function result(r) {
      const cover = r.cover_id
        ? el("span", { class: "cover" }, el("img", { src: N.thumb(r.cover_id), alt: "", loading: "lazy", referrerpolicy: "no-referrer" }))
        : N.paint(el("span", { class: "cover cover--drawn" }, [el("span", { class: "cover__title", text: N.shortTitle(r.title) }), el("span", { class: "cover__author", text: r.author })]), { spine: "#5d6a6c", ink: "#fbf6ea", accent: "#c9d3d2" });
      const n = el("button", { type: "button", class: "result", onclick: () => sheet(r, n) }, [
        cover, el("span", { class: "result__title", text: r.title }), el("span", { class: "result__by", text: [r.author, r.published].filter(Boolean).join(", ") })]);
      return n;
    }

    async function look() {
      const q = input.value.trim(), mineTurn = ++turn;
      own(q);
      if (q.length < 2) { out.replaceChildren(); note.textContent = ""; return; }
      note.textContent = "Looking…";
      try {
        const found = await N.api("api/search?q=" + encodeURIComponent(q));
        if (mineTurn !== turn) return;
        note.textContent = found.length ? "" : "No match in the catalog.";
        out.replaceChildren(...found.map(result), byHand(q));
      } catch (e) {
        if (mineTurn !== turn) return;
        note.textContent = e.message;
        out.replaceChildren(byHand(q));
      }
    }
    input.addEventListener("input", () => { clearTimeout(timer); own(input.value.trim()); timer = setTimeout(look, 400); });
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(timer); look(); } });

    /** Where does it go? */
    function sheet(r, tile) {
      const title = el("input", { class: "sheet__line", value: r.title, "aria-label": "Title", placeholder: "Title" });
      const author = el("input", { class: "sheet__line sheet__line--small", value: r.author, "aria-label": "Author", placeholder: "Author" });
      const buttons = PLACES.map((p) => el("button", { type: "button", class: "pill" + (p.ask ? " pill--strong" : ""), text: p.text, onclick: () => add(p) }));
      const box = el("div", { class: "layer sheet", role: "dialog", "aria-modal": "true", "aria-label": `Add ${r.title}` },
        el("div", { class: "sheet__box" }, [
          r.cover_id ? el("img", { class: "sheet__cover", src: N.thumb(r.cover_id), alt: "", referrerpolicy: "no-referrer" }) : null,
          el("div", { class: "sheet__text" }, [
            ...(r.byHand ? [title, author] : [el("h2", { text: r.title }), el("p", { text: [r.author, r.published, r.pages && `${r.pages} pages`].filter(Boolean).join(" · ") })]),
            el("div", { class: "sheet__go" }, buttons),
          ]),
        ]));
      box.addEventListener("click", (e) => { if (e.target === box) shut(); });
      const shut = N.layer(box, () => shut());
      (r.byHand ? author : buttons[0]).focus();

      async function add(place) {
        const body = r.byHand ? { title: title.value, author: author.value } : { title: r.title, author: r.author, published: r.published, pages: r.pages, ol_key: r.ol_key };
        buttons.forEach((b) => { b.disabled = true; });
        let book;
        try {
          book = await N.api("api/books", { body: { ...body, ...place.body() } });
        } catch (e) {
          buttons.forEach((b) => { b.disabled = false; });
          toast(e.message, "crit");
          return;
        }
        N.put(book);
        if (r.cover_id) {
          try { N.put(await N.api(`api/books/${book.id}/cover`, { body: { cover_id: r.cover_id } })); }
          catch (e) { toast("Added, but the cover didn't download. You can pick one later."); }
        }
        let message = place.done;
        if (place.ask) {
          try { N.put(await N.api(`api/books/${book.id}/request`, { method: "POST" })); }
          catch (e) { message = null; toast("Added to the pile, but not sent. " + e.message, "crit"); }
        }
        if (message) toast(message);
        shut();
        if (tile) { tile.classList.add("is-added"); tile.disabled = true; }
        input.focus(); input.select();
      }
    }
  };
})();
