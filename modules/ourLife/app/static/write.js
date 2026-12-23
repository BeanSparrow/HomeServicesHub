/* Writing a page. Everything saves by itself; words are also kept on the device until the hub has them. */
(function () {
  "use strict";
  const { el, toast } = window.HSH, { $, $$, call, store, calm, wait, base } = window.Life;
  const start = JSON.parse($("#state").textContent), day = start.page.day, who = start.page.who;
  let page = start.page;

  const picker = $("#day");
  picker.addEventListener("change", async () => { if (picker.value && picker.value !== day) { if (!page.locked && !(await flush())) return; location.href = `${base}write?day=${picker.value}`; } });
  if (page.locked) return;

  const text = $("#text"), prints = $("#prints"), status = $("#status"), busy = $("#busy"), shuffle = $("#shuffle"), offer = $("#offer");
  const key = `life-draft-${who}-${day}`;
  let saved = page.text, timer = null, saving = null;

  const grow = () => { text.style.height = "auto"; text.style.height = `${text.scrollHeight + 4}px`; };
  const say = (words) => { status.textContent = words; };
  function tell() {
    shuffle.hidden = page.photos < 2;
    if (!page.saved_at) return say("");
    const last = new Date(page.locks_at), when = last.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
    say(`Saved. You can change it until ${when}.`);
  }

  /* ---------- Words ---------- */
  async function save() {
    clearTimeout(timer);
    if (saving) await saving;
    const now = text.value;
    if (now.trimEnd() === saved) { store.set(key, null); return true; }
    say("Saving…");
    saving = call("PATCH", `api/pages/${day}`, { who, text: now, version: page.version });
    try {
      page = (await saving).page;
      saved = page.text;
      if (text.value === now) store.set(key, null);
      tell();
      return true;
    } catch (e) {
      say(e.offline ? "Not saved yet. Your words are kept on this device until you're back on the home Wi-Fi." : `Not saved: ${e.message}`);
      if (e.status === 409) conflict();
      return false;
    } finally { saving = null; }
  }
  /** The page was changed on another device: put its words first, then these, so nothing is lost. */
  function conflict() {
    status.append(" ", el("button", { class: "quiet", type: "button", text: "Keep both versions", onclick: async () => {
      try {
        const theirs = (await latest()).page;
        const own = text.value.trim();
        text.value = theirs.text.includes(own) ? theirs.text : `${theirs.text}\n\n${own}`;
        page = theirs; saved = theirs.text;
        keep(); grow(); await save();
      } catch (e) { toast(e.message, "crit"); }
    } }));
  }
  /** Words not saved yet, with the version of the page they were based on. */
  const keep = () => store.set(key, JSON.stringify({ text: text.value, version: page.version }));
  async function latest() {
    let r;
    try { r = await fetch(`${base}write?day=${day}`); } catch (e) { throw new Error("Can't reach home. Are you on the home Wi-Fi?"); }
    const doc = new DOMParser().parseFromString(await r.text(), "text/html"), state = $("#state", doc);
    if (!state) throw new Error("Reload to continue.");
    return { page: JSON.parse(state.textContent).page, html: $("#prints", doc) ? $("#prints", doc).innerHTML : "" };
  }
  const flush = async () => { for (const c of $$("input.print__caption")) if (c.value !== c.defaultValue) await caption(c); return save(); };
  text.addEventListener("input", () => { grow(); keep(); clearTimeout(timer); timer = setTimeout(save, 1000); });
  addEventListener("online", save);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && !saving && text.value.trimEnd() !== saved) {      // leaving: one last try that outlives the page
      call("PATCH", `api/pages/${day}`, { who, text: text.value, version: page.version }, { keepalive: true }).then((r) => { page = r.page; saved = page.text; if (text.value.trimEnd() === saved) store.set(key, null); tell(); }, () => {});
    }
  });

  /* ---------- Photos ---------- */
  function show(data) { page = { ...data.page, version: Math.max(page.version, data.page.version) }; prints.innerHTML = data.html; tell(); }   // server-made, escaped

  async function caption(input) {
    const value = input.value;
    try { await call("PATCH", `api/photos/${input.closest(".print").dataset.id}`, { who, caption: value }); input.defaultValue = value; } catch (e) { toast(e.message, "crit"); }
  }
  prints.addEventListener("change", (e) => { if (e.target.matches("input.print__caption")) caption(e.target); });

  $("#files").addEventListener("change", async (e) => {
    const files = [...e.target.files];
    e.target.value = "";
    await add(files);
  });
  async function add(files) {
    if (!files.length || busy.textContent) return;
    for (const c of $$("input.print__caption")) if (c.value !== c.defaultValue) await caption(c);
    const elsewhere = [], failed = [];
    for (const [i, file] of files.entries()) {
      busy.textContent = files.length > 1 ? `Adding ${i + 1} of ${files.length}…` : "Adding…";
      const form = new FormData();
      form.append("who", who);
      form.append("photo", file);
      try {
        const data = await call("POST", `api/pages/${day}/photos`, form);
        show(data);
        if (data.taken && data.taken !== day) elsewhere.push(data);
      } catch (err) {
        failed.push(err.message);
        if (err.offline || err.status === 423) break;
      }
    }
    busy.textContent = "";
    if (failed.length) toast(failed.length > 1 ? `${failed.length} photos weren't added. ${failed[0]}` : failed[0], "crit");
    suggest(elsewhere);
  }

  /** Photos taken on another day: offer to put them on that day's page. */
  function suggest(photos) {
    const first = photos[0];
    if (!first) return;
    const group = photos.filter((p) => p.taken === first.taken), rest = photos.filter((p) => p.taken !== first.taken), one = group.length === 1;
    const next = () => { offer.hidden = true; suggest(rest); };
    offer.replaceChildren(
      el("p", { text: `${one ? "One photo was" : `${group.length} photos were`} taken on ${first.taken_text}.` }),
      el("button", { class: "tool", type: "button", text: `Put ${one ? "it" : "them"} on that day`, onclick: async () => {
        try {
          if (!(await flush())) return;
          await call("POST", "api/photos/move", { who, ids: group.map((p) => p.id), day: first.taken });
          if (rest.length) { await refresh(); next(); } else location.href = `${base}write?day=${first.taken}`;
        } catch (e) { toast(e.message, "crit"); }
      } }),
      el("button", { class: "tool", type: "button", text: "Keep here", onclick: next }));
    offer.hidden = false;
  }
  async function refresh() { const now = await latest(); prints.innerHTML = now.html; page = now.page; tell(); }

  prints.addEventListener("click", async (e) => {
    const off = e.target.closest(".print__off");
    if (!off) return;
    const id = off.closest(".print").dataset.id;
    try {
      show(await call("PATCH", `api/photos/${id}`, { who, shown: false }));
      $$(".undo").forEach((n) => n.remove());
      const bar = el("div", { class: "undo", role: "status" }, [el("span", { text: "Photo taken off" }), el("button", { type: "button", text: "Put it back", onclick: async () => {
        bar.remove();
        try { show(await call("PATCH", `api/photos/${id}`, { who, shown: true })); } catch (err) { toast(err.message, "crit"); }
      } })]);
      document.body.append(bar);
      setTimeout(() => bar.remove(), 8000);
    } catch (err) { toast(err.message, "crit"); }
  });
  shuffle.addEventListener("click", async () => { try { await flush(); show(await call("PATCH", `api/pages/${day}`, { who, shuffle: true })); } catch (e) { toast(e.message, "crit"); } });

  const paper = $(".paper--mine");
  paper.addEventListener("dragover", (e) => { if ([...e.dataTransfer.types].includes("Files")) { e.preventDefault(); paper.classList.add("is-over"); } });
  paper.addEventListener("dragleave", (e) => { if (!paper.contains(e.relatedTarget)) paper.classList.remove("is-over"); });
  paper.addEventListener("drop", (e) => { if (e.dataTransfer.files.length) { e.preventDefault(); paper.classList.remove("is-over"); add([...e.dataTransfer.files]); } });

  /* ---------- Done: today's page goes into its envelope ---------- */
  $("#done").addEventListener("click", async () => {
    if (busy.textContent) return toast("Photos are still being added");
    if (!(await flush())) return;
    if (!page.saved_at) return toast("The page is still empty");
    if (!start.today) { location.href = start.read; return; }
    const seal = el("div", { class: "sealing", role: "status" }, [
      el("div", { class: "envelope is-open" }, ["back", "letter", "front", "flap", "seal"].map((p) => el("span", { class: `envelope__${p}` }))),
      el("p", { text: "Sealed until morning" })]);
    document.body.append(seal);
    if (!calm.matches) await wait(250);
    seal.firstChild.classList.remove("is-open");
    await wait(1700);
    location.href = base;
  });

  let kept = null;
  try { kept = JSON.parse(store.get(key)); } catch (e) { /* unreadable: ignore it */ }
  if (kept && kept.text.trimEnd() !== page.text) {          // left over from a visit that couldn't save
    text.value = kept.text;
    if (kept.version === page.version) save();
    else { say("These words weren't saved, and the page has changed since."); conflict(); }
  } else { store.set(key, null); tell(); }
  grow();
  addEventListener("resize", grow);
})();
