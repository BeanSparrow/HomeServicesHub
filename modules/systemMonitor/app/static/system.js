/* System module: container page (log viewer + restart). Needs /kit/hsh.js. */
(function () {
  "use strict";
  const RANK = { debug: 0, info: 1, warn: 2, crit: 3 };
  const MAX_LINES = 10000;
  const POLL_MS = 2000;

  function logViewer(root) {
    const url = root.dataset.url;
    const view = root.querySelector("[data-view]");
    const status = root.querySelector("[data-status]");
    const jump = root.querySelector("[data-jump]");
    const filterInput = root.querySelector("[data-filter]");
    const followBtn = root.querySelector("[data-follow]");
    const wrapBtn = root.querySelector("[data-wrap]");
    const st = { tail: 500, stream: "all", level: "all", filter: "", follow: true, cursor: null,
                 total: 0, unseen: 0, busy: false, gen: 0, state: "" };

    const pressed = (group, attr, value) =>
      root.querySelectorAll(`[${attr}]`).forEach((b) => b.setAttribute("aria-pressed", String(b.getAttribute(attr) === String(value))));

    const atBottom = () => view.scrollHeight - view.scrollTop - view.clientHeight < 40;
    const toBottom = () => { view.scrollTop = view.scrollHeight; st.unseen = 0; jump.hidden = true; };

    function visible(row) {
      if (st.level !== "all" && RANK[row.dataset.level] < RANK[st.level]) return false;
      return !st.filter || row.dataset.text.includes(st.filter);
    }

    function rowFor(line) {
      const row = document.createElement("div");
      row.className = `sm-line sm-line--${line.level}`;
      row.dataset.level = line.level;
      row.dataset.text = line.text.toLowerCase();
      const ts = document.createElement("span");
      ts.className = "sm-line__ts";
      ts.textContent = line.ts.slice(11, 23);
      ts.title = line.ts.replace("T", " ");
      const text = document.createElement("span");
      text.className = "sm-line__text";
      text.textContent = line.text;
      if (line.stream === "stderr") ts.title += " · stderr";
      row.append(ts, text);
      row.hidden = !visible(row);
      return row;
    }

    function updateStatus() {
      const shown = view.querySelectorAll(".sm-line:not([hidden])").length;
      const parts = [`${st.total} line${st.total === 1 ? "" : "s"}`];
      if (shown !== st.total) parts.push(`${shown} shown`);
      if (st.state && st.state !== "running") parts.push(`container is ${st.state}`);
      parts.push(st.follow ? "following" : "paused");
      status.textContent = parts.join(" · ");
    }

    function append(lines, replace) {
      const stick = replace || atBottom();
      if (replace) { view.replaceChildren(); st.total = 0; }
      if (!lines.length && replace) {
        view.innerHTML = '<p class="hsh-muted sm-logs__empty">No log lines.</p>';
      } else if (lines.length) {
        view.querySelector(".sm-logs__empty")?.remove();
        const frag = document.createDocumentFragment();
        lines.forEach((l) => frag.append(rowFor(l)));
        view.append(frag);
        st.total += lines.length;
        while (st.total > MAX_LINES && view.firstElementChild) { view.firstElementChild.remove(); st.total--; }
      }
      if (stick) toBottom();
      else if (lines.length) { st.unseen += lines.length; jump.textContent = `${st.unseen} new line${st.unseen === 1 ? "" : "s"} ↓`; jump.hidden = false; }
      updateStatus();
    }

    async function load() {
      const gen = ++st.gen;
      status.textContent = "Loading…";
      try {
        const data = await HSH.api(`${url}?tail=${st.tail}&stream=${st.stream}`);
        if (gen !== st.gen) return;
        st.cursor = data.cursor; st.state = data.state;
        append(data.lines, true);
      } catch (e) {
        if (gen === st.gen) status.textContent = `Couldn't load logs: ${e.message}`;
      }
    }

    async function poll() {
      if (!st.follow || st.busy) return;
      if (!st.cursor) return load();
      st.busy = true;
      const gen = st.gen;
      try {
        const data = await HSH.api(`${url}?since=${st.cursor}&stream=${st.stream}`);
        if (gen !== st.gen) return;
        st.state = data.state;
        if (data.cursor) st.cursor = data.cursor;
        append(data.lines, false);
      } catch (e) {
        status.textContent = `Reconnecting… (${e.message})`;
      } finally {
        st.busy = false;
      }
    }

    function refilter() {
      view.querySelectorAll(".sm-line").forEach((r) => { r.hidden = !visible(r); });
      updateStatus();
    }

    root.querySelectorAll("[data-tail]").forEach((b) => b.addEventListener("click", () => {
      st.tail = Number(b.dataset.tail); pressed("tail", "data-tail", st.tail); load();
    }));
    root.querySelectorAll("[data-stream]").forEach((b) => b.addEventListener("click", () => {
      st.stream = b.dataset.stream; pressed("stream", "data-stream", st.stream); load();
    }));
    root.querySelectorAll("[data-level]").forEach((b) => b.addEventListener("click", () => {
      st.level = b.dataset.level; pressed("level", "data-level", st.level); refilter();
    }));
    let t;
    filterInput.addEventListener("input", () => {
      clearTimeout(t);
      t = setTimeout(() => { st.filter = filterInput.value.trim().toLowerCase(); refilter(); }, 150);
    });
    followBtn.addEventListener("click", () => {
      st.follow = !st.follow;
      followBtn.setAttribute("aria-pressed", String(st.follow));
      if (st.follow) { poll(); toBottom(); }
      updateStatus();
    });
    wrapBtn.addEventListener("click", () => {
      const on = wrapBtn.getAttribute("aria-pressed") !== "true";
      wrapBtn.setAttribute("aria-pressed", String(on));
      view.classList.toggle("sm-logs__view--nowrap", !on);
    });
    jump.addEventListener("click", toBottom);
    view.addEventListener("scroll", () => { if (atBottom()) { st.unseen = 0; jump.hidden = true; } });

    load();
    HSH.autoRefresh(poll, POLL_MS);
  }

  function restartButton(btn) {
    btn.addEventListener("click", async () => {
      const self = btn.dataset.self === "1";
      const ok = await HSH.confirm({
        title: `Restart ${btn.dataset.name}?`,
        text: self
          ? "This container serves this page, so the connection will drop for a few seconds. The page reloads by itself."
          : "It stops (up to 10 s), then starts again. Anything it was doing is interrupted.",
        okText: "Continue",
      });
      if (!ok) return;
      const r = await HSH.requestPin({
        title: "Restart container",
        text: "Enter your PIN.",
        onSubmit: async (pin) => {
          try {
            return { ok: true, value: await HSH.api(btn.dataset.url, { method: "POST", body: { pin } }) };
          } catch (e) {
            if (e.status === 401 || e.status === 429) return { ok: false, error: e.message };
            // Restarting the proxy or this module cuts our own request; that's expected.
            if (self && (!e.status || e.status >= 502)) return { ok: true, value: { dropped: true } };
            throw e;
          }
        },
      });
      if (!r) return;
      HSH.toast(r.dropped ? "Restarting… reloading shortly" : "Restarted");
      setTimeout(() => location.reload(), r.dropped ? 8000 : 2500);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const logs = document.querySelector("[data-logs]");
    if (logs) logViewer(logs);
    const btn = document.getElementById("restart");
    if (btn) restartButton(btn);
  });
})();
