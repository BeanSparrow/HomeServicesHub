/* Our Life: signing in, reading, the photo viewer. Text from pages is only ever set as text, never as HTML. */
(function () {
  "use strict";
  const { el, toast, requestPin, protectedAction } = window.HSH;
  const base = document.body.dataset.base;
  const $ = (s, root) => (root || document).querySelector(s), $$ = (s, root) => [...(root || document).querySelectorAll(s)];
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { v == null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch (e) { /* storage off */ } },
  };

  const signIn = (remember) => requestPin({
    title: "Your PIN",
    onSubmit: async (pin) => {
      const r = await fetch(`${base}api/hello`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin, remember }) });
      const data = await r.json().catch(() => ({}));
      return r.ok ? { ok: true, value: data } : { ok: false, error: data.error || "Something went wrong" };
    },
  });

  /** Call the API. body: an object (JSON) or FormData. If the visit has timed out, asks for the PIN and tries again. */
  let asking = null;
  async function call(method, path, body, opts) {
    const form = body instanceof FormData;
    let r;
    try {
      r = await fetch(base + path, { method, body: form ? body : JSON.stringify(body || {}), headers: form ? {} : { "Content-Type": "application/json" }, ...opts });
    } catch (e) {
      throw Object.assign(new Error("Can't reach home. Are you on the home Wi-Fi?"), { offline: true });
    }
    const data = await r.json().catch(() => ({}));
    if (r.status === 401 && !(opts && opts.keepalive)) {
      asking = asking || signIn(false).finally(() => { asking = null; });
      if (await asking) return call(method, path, body, opts);
    }
    if (!r.ok) throw Object.assign(new Error(data.error || "Something went wrong. Try again."), { status: r.status });
    return data;
  }
  window.Life = { $, $$, call, store, calm, wait, base };

  /* ---------- Sign in and out ---------- */
  const hello = $("#hello");
  if (hello) {
    const keep = $("#hello-keep");
    keep.checked = matchMedia("(max-width: 767px)").matches;      // a phone is one person's; the tablet is everyone's
    const open = async () => { if (await signIn(keep.checked)) location.replace(hello.dataset.next); };
    $("#hello-pin").addEventListener("click", open);
  }
  const bye = $("#bye");
  if (bye) bye.addEventListener("click", async () => { await call("POST", "api/bye"); location.replace(`${base}hello`); });

  /* ---------- Yesterday's envelope: sealed until it has been opened on this device ---------- */
  const envelope = $("#envelope");
  if (envelope) {
    const sealed = envelope.classList.contains("envelope--fresh") && store.get("life-opened") !== envelope.dataset.day;
    envelope.classList.toggle("is-open", !sealed);
    if (!sealed && envelope.classList.contains("envelope--fresh")) $(".envelope__label", envelope).textContent = "Read yesterday again";
    envelope.addEventListener("click", async (e) => {
      store.set("life-opened", envelope.dataset.day);
      if (!sealed || calm.matches || e.metaKey || e.ctrlKey) return;
      e.preventDefault();
      envelope.classList.add("is-open");
      await wait(850);
      location.href = envelope.href;
    });
    addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
  }

  /* ---------- Stars ---------- */
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-star]");
    if (!b) return;
    const on = b.getAttribute("aria-pressed") !== "true";
    b.setAttribute("aria-pressed", on);
    try { await call("PUT", `api/days/${b.dataset.star}/star`, { on }); } catch (err) { b.setAttribute("aria-pressed", !on); toast(err.message, "crit"); }
  });

  /* ---------- Year: show everyone, starred days, or one person ---------- */
  const chips = $("#chips");
  if (chips) chips.addEventListener("click", (e) => {
    const chip = e.target.closest(".chip");
    if (!chip) return;
    $$(".chip", chips).forEach((c) => c.setAttribute("aria-pressed", c === chip));
    const show = chip.dataset.show;
    $$("a.cell").forEach((c) => c.classList.toggle("is-dim", !(show === "all" || (show === "star" ? c.classList.contains("cell--star") : c.dataset.people.split(" ").includes(show)))));
  });

  /* ---------- Photo viewer ---------- */
  function view(prints, at) {
    const img = el("img", { alt: "" }), caption = el("p", { class: "viewer__caption" }), when = el("p", { class: "viewer__when" });
    const link = el("a", { class: "quiet", text: "Save original" });
    const cover = el("button", { class: "quiet", type: "button", onclick: async () => {
      try { const { year } = await call("PUT", "api/cover", { photo: Number(prints[at].dataset.id) }); toast(`On the cover of ${year}`); } catch (e) { toast(e.message, "crit"); }
    } });
    const step = (n) => { const next = at + n; if (next >= 0 && next < prints.length) { at = next; draw(); } };
    const arrow = (text, label, n) => el("button", { class: "viewer__step", type: "button", "aria-label": label, text, onclick: () => step(n) });
    const prev = arrow("‹", "Previous photo", -1), next = arrow("›", "Next photo", 1);
    const box = el("dialog", { class: "viewer", "aria-label": "Photo" }, [
      el("div", { class: "viewer__stage" }, [prev, img, next]), caption, when,
      el("div", { class: "viewer__foot" }, [cover, link, el("button", { class: "quiet", type: "button", text: "Close", onclick: () => box.close() })]),
    ]);
    function draw() {
      const p = prints[at], day = p.closest(".spread");
      img.src = `${base}photo/${p.dataset.id}/page`;
      const words = $("figcaption", p);
      img.alt = caption.textContent = words ? words.textContent : "";
      when.textContent = day.dataset.date;
      cover.textContent = `Use as the ${day.dataset.day.slice(0, 4)} cover`;
      link.href = `${base}photo/${p.dataset.id}/original`;
      prev.disabled = at === 0; next.disabled = at === prints.length - 1;
    }
    let down = null;
    img.addEventListener("pointerdown", (e) => { down = e.clientX; });
    img.addEventListener("pointerup", (e) => { if (down != null && Math.abs(e.clientX - down) > 40) step(e.clientX < down ? 1 : -1); down = null; });
    img.draggable = false;
    box.addEventListener("keydown", (e) => { if (e.key === "ArrowLeft") step(-1); if (e.key === "ArrowRight") step(1); });
    box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
    box.addEventListener("close", () => { box.remove(); $(".print__open", prints[at]).focus(); });
    draw();
    document.body.append(box);
    box.showModal();
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest(".spread .print__open");
    if (b) { const all = $$(".spread .print"); view(all, all.indexOf(b.closest(".print"))); }
  });

  /* ---------- Closing note ---------- */
  const closing = $("#closing");
  if (closing) {
    const { year, who } = closing.dataset, text = $("textarea", closing), key = `life-closing-${who}-${year}`;
    if (store.get(key) != null) text.value = store.get(key);
    text.addEventListener("input", () => store.set(key, text.value));
    $("button", closing).addEventListener("click", async () => {
      try { await call("PUT", `api/years/${year}/closing`, { who, text: text.value }); store.set(key, null); location.href = `${base}year/${year}`; } catch (e) { toast(e.message, "crit"); }
    });
  }

  /* ---------- Reopening a locked page ---------- */
  $$("[data-reopen]").forEach((b) => b.addEventListener("click", async () => {
    try { if (await protectedAction({ title: "Reopen for an hour", text: b.dataset.title, url: `${base}api/reopen`, body: { page: Number(b.dataset.reopen) } })) location.reload(); } catch (e) { toast(e.message, "crit"); }
  }));
})();
