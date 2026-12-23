/* Hub dashboard: renders module tiles + widgets from /api/dashboard JSON.
   All module-provided text goes through textContent (never innerHTML). */
(function () {
  "use strict";
  const { el, icon, api, autoRefresh, toast } = window.HSH;
  const REFRESH_MS = 30000;

  const tilesEl = document.getElementById("tiles");
  const alertsEl = document.getElementById("alerts");
  const emptyEl = document.getElementById("empty");

  const dotClass = (state) => "hsh-dot" + (state && state !== "off" ? " hsh-dot--" + state : "");

  function renderWidget(w, manifest) {
    if (!w) return el("p", { class: "hsh-muted hub-tile__desc", text: manifest.description || "Open" });
    if (!w.items.length) return el("p", { class: "hsh-muted", text: w.empty || "Nothing to show" });

    if (w.type === "stat") {
      return el("div", { class: "hsh-stat" }, w.items.map((it) =>
        el("div", { class: "hsh-stat__item" }, [
          el("div", {}, [
            el("span", { class: "hsh-stat__value", text: it.value }),
            it.unit ? el("span", { class: "hsh-stat__unit", text: it.unit }) : null,
          ]),
          el("span", { class: "hsh-stat__label", text: it.label }),
        ])));
    }
    // list + status share the row layout
    return el("ul", { class: "hsh-list" }, w.items.map((it) =>
      el("li", {}, [
        it.state ? el("span", { class: dotClass(it.state) }) : null,
        el("span", { class: "hsh-list__text", text: it.text || it.label }),
        it.meta ? el("span", { class: "hsh-list__meta", text: it.meta }) : null,
      ])));
  }

  function renderTile(m) {
    const mf = m.manifest;
    const tile = el("a", { class: "hub-tile", href: m.path, "data-module": m.id }, [
      el("div", { class: "hub-tile__head" }, [
        el("span", { class: "hub-tile__icon" }, icon(mf.icon)),
        el("span", { class: "hub-tile__name", text: mf.name }),
        m.status === "degraded" ? el("span", { class: "hsh-badge hsh-badge--warn", text: "Degraded" }) : null,
      ]),
      el("div", { class: "hub-tile__body" }, renderWidget(m.widget, mf)),
    ]);
    tile.style.setProperty("--tile-color", mf.color);
    return tile;
  }

  function renderAlerts(alerts) {
    alertsEl.replaceChildren(...alerts.map((a) =>
      el("a", { class: "hsh-alert" + (a.level !== "info" ? " hsh-alert--" + a.level : ""), href: a.link }, [
        icon(a.level === "info" ? "check" : "alert"),
        el("span", { class: "hsh-spacer", text: a.text }),
        el("span", { class: "hsh-alert__module", text: a.module }),
      ])));
    alertsEl.hidden = alerts.length === 0;
  }

  function render(data) {
    renderAlerts(data.alerts || []);
    tilesEl.replaceChildren(...data.modules.map(renderTile));
    emptyEl.hidden = data.modules.length > 0;
  }

  async function refresh(force) {
    const data = await api("/api/dashboard" + (force ? "?refresh=1" : ""));
    render(data);
  }

  render(JSON.parse(document.getElementById("initial-data").textContent));
  autoRefresh(() => refresh(false), REFRESH_MS);

  // Auto (this device's own setting), light, dark, and round again. Remembered on this device, for every module.
  const themeBtn = document.getElementById("theme");
  const THEMES = { auto: ["Auto", "light"], light: ["Light", "dark"], dark: ["Dark", "auto"] };
  function showTheme() {
    const mode = HSH.theme.get();
    themeBtn.replaceChildren(icon({ auto: "auto", light: "sun", dark: "moon" }[mode]));
    themeBtn.setAttribute("aria-label", `Light or dark: ${THEMES[mode][0]}`);
    themeBtn.title = `Light or dark: ${THEMES[mode][0]}`;
  }
  themeBtn.addEventListener("click", () => {
    HSH.theme.set(THEMES[HSH.theme.get()][1]);
    showTheme();
    const name = HSH.theme.get() === "auto" ? "Auto: follows this device" : THEMES[HSH.theme.get()][0];
    // A wallpaper is always dark glass, so say why nothing changed here.
    const held = document.documentElement.classList.contains("hsh-wall") && HSH.theme.get() !== "dark";
    toast(held ? `${name}. Shows here once the wallpaper is Plain` : name);
  });
  addEventListener("storage", showTheme);
  showTheme();

  document.getElementById("refresh").addEventListener("click", async () => {
    try { await refresh(true); toast("Updated"); }
    catch (e) { toast("Hub unreachable", "crit"); }
  });

  // Wallpaper picker (per device). hsh-wallpaper.js loads after the page, so check at click time.
  document.getElementById("wallpaper").addEventListener("click", () => {
    if (window.HSH.wallpaper) window.HSH.wallpaper.openPicker();
    else toast("Wallpapers are still loading, try again", "crit");
  });
})();
