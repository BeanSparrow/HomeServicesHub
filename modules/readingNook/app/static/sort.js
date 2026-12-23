/* Sort the books found on an e-reader: one cover, one tap. Read ones drop onto the shelf below. */
(function () {
  "use strict";
  const N = window.Nook, { el, toast } = window.HSH;
  const pile = JSON.parse(document.getElementById("pile-data").textContent);
  const stageEl = document.getElementById("sorter"), shelfEl = document.getElementById("sorted");
  const done = [];                       // answered in this visit, newest last, for "Go back one"
  const total = pile.length;
  let busy = false;

  const button = (text, fn, strong) => el("button", { type: "button", class: "pill" + (strong ? " pill--strong" : ""), text, onclick: fn });
  const left = () => (pile.length === 1 ? "Last one" : `${pile.length} to go`);

  function shelve(book) {
    const { node } = N.spine(book, 150);
    node.dataset.id = book.id;
    node.addEventListener("click", () => { location.href = `${N.base}#book-${book.id}`; });
    shelfEl.append(node);
    shelfEl.scrollLeft = shelfEl.scrollWidth;
    return node;
  }

  function foot() {
    return el("div", { class: "sorter__foot" }, [
      done.length ? el("button", { type: "button", class: "quiet", text: "Go back one", onclick: back }) : null,
      pile.length > 1 ? el("button", { type: "button", class: "quiet", text: "Ask me later", onclick: () => { if (!busy) { pile.push(pile.shift()); draw(); } } }) : null,
    ]);
  }

  function draw() {
    const b = pile[0];
    if (!b) return finish();
    const since = b.loaded ? `On your Nook since ${new Date(b.loaded + "T12:00").toLocaleDateString(undefined, { month: "long", year: "numeric" })}` : "";
    const ask = el("div", { class: "sorter__ask" }, [
      button("Read it", () => when(b, ask), true), button("Reading it", () => answer(b, { answer: "reading" })),
      button("Up next", () => answer(b, { answer: "want" })), button("Not mine", () => answer(b, { answer: "skip" })),
    ]);
    stageEl.replaceChildren(
      el("div", { class: "sorter__cover" }, N.cover(b)),
      el("div", { class: "sorter__side" }, [
        el("p", { class: "sorter__left", text: left() }), el("h2", { text: b.title }), el("p", { class: "sorter__by", text: b.author }),
        since ? el("p", { class: "sorter__since", text: since }) : null, ask, foot(),
      ]));
    if (!N.calm.matches) stageEl.querySelector(".cover").animate([{ opacity: 0, transform: "translateX(40px) rotate(3deg)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: "ease-out" });
    if (done.length) ask.firstChild.focus({ preventScroll: true });
    if (pile[1] && pile[1].cover) new Image().src = `${N.base}covers/${pile[1].cover}`;
  }

  /** "Read it": stars if wanted, then one tap on when. */
  function when(b, ask) {
    let rating = 0;
    const read = (finished) => answer(b, { answer: "finished", finished, rating: rating || null });
    const now = new Date().getFullYear(), from = b.loaded ? Number(b.loaded.slice(0, 4)) : now - 4;
    const years = Array.from({ length: Math.min(now - from + 1, 8) }, (_, i) => String(now - i));
    const other = el("input", { type: "date", class: "panel__input", max: N.today(), "aria-label": "Another day" });
    const set = button("Use this day", () => { if (other.value) read(other.value); });
    set.hidden = true;
    other.addEventListener("input", () => { set.hidden = !other.value; });
    const guess = b.opened ? button(`Around ${N.niceDate(b.opened)}`, () => read(b.opened), true) : null;
    ask.classList.add("sorter__ask--when");
    ask.replaceChildren(
      N.stars(() => rating, (v) => { rating = v; }).node,
      el("p", { text: "When did you finish it?" }),
      el("div", { class: "sorter__whens" }, [guess, ...years.map((y) => button(y, () => read(y))), button("Can't remember", () => read(null))]),
      el("label", { class: "sorter__day" }, ["Another day ", other, set]),
      guess ? el("p", { class: "sorter__since", text: "That's the last day it was open on your Nook." }) : null,
      el("button", { type: "button", class: "quiet", text: "I haven't read it", onclick: draw }));
    (guess || ask.querySelector(".pill")).focus({ preventScroll: true });
  }

  /** A copy of the spine drops from the cover to its place; the shelf itself would clip it. */
  function fly(spine, from) {
    if (N.calm.matches) return;
    const to = spine.getBoundingClientRect(), ghost = spine.cloneNode(true);
    ghost.setAttribute("aria-hidden", "true");
    ghost.tabIndex = -1;
    Object.assign(ghost.style, { position: "fixed", left: `${to.left}px`, top: `${to.top}px`, zIndex: 30, pointerEvents: "none" });
    document.body.append(ghost);
    spine.style.visibility = "hidden";
    const land = () => { ghost.remove(); spine.style.visibility = ""; };
    ghost.animate([{ transform: `translate(${from.left + from.width / 2 - to.left}px, ${from.top + 60 - to.top}px) scale(1.5)`, opacity: 0.3 }, { transform: "translateY(-16px)", opacity: 1, offset: 0.75 }, { transform: "none" }],
      { duration: 560, easing: "cubic-bezier(.3,.8,.4,1)" }).finished.then(land, land);
  }

  async function answer(b, body) {
    if (busy) return;
    busy = true;
    stageEl.classList.add("is-busy");
    try {
      const { book, already } = await N.api(`api/sort/${b.id}`, { body });
      const cover = stageEl.querySelector(".cover"), start = cover.getBoundingClientRect();
      done.push({ item: b, book });
      pile.shift();
      if (already) toast("That one was already in the nook");
      const spine = body.answer === "finished" && book && !already ? shelve(book) : null;
      draw();
      if (spine) fly(spine, start);
    } catch (e) { toast(e.message, "crit"); }
    busy = false;
    stageEl.classList.remove("is-busy");
  }

  async function back() {
    if (busy || !done.length) return;
    busy = true;
    const last = done[done.length - 1];
    try {
      await N.api(`api/sort/${last.item.id}/undo`, { method: "POST" });
      done.pop();
      pile.unshift(last.item);
      const spine = last.book && shelfEl.querySelector(`[data-id="${last.book.id}"]`);
      if (spine) spine.remove();
      draw();
    } catch (e) { toast(e.message, "crit"); }
    busy = false;
  }

  function finish() {
    const read = shelfEl.children.length;
    stageEl.replaceChildren(el("div", { class: "sorter__end" }, [
      el("h2", { text: read ? `${N.plural(read, "book")} on your shelf.` : total ? "All sorted." : "Nothing to sort right now." }),
      el("a", { class: "pill pill--strong", href: N.base, text: "See the shelf" }), foot(),
    ]));
  }

  [...N.books.values()].filter((b) => b.status === "finished").forEach(shelve);
  draw();
})();
