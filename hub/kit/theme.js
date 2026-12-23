/* ==========================================================================
   Home Services Hub: light or dark (served by the hub at /kit/theme.js).
   Load it in <head> without "defer", before the stylesheets, so a page never flashes the wrong colors.

   Sets <html data-theme="light|dark"> from this device's choice, or from the device's own setting on "auto".
   The choice is kept in the browser and shared by the hub and every module.
     HSH.theme.get()      "auto" | "light" | "dark"
     HSH.theme.set(mode)
     HSH.theme.wall(on, opacity)   used by hsh-wallpaper.js

   A wallpaper is always dark glass, so while one is showing data-theme is "dark" whatever the choice is
   (the choice is kept, and applies again on "Plain"). A page with its own scene opts out of wallpapers
   with <html data-scene="own">, and always follows the light/dark choice.
   ========================================================================== */
(function () {
  "use strict";
  const KEY = "hsh-theme", root = document.documentElement, device = matchMedia("(prefers-color-scheme: dark)");
  let mode = "auto", wall = false;

  function read() {
    let saved = null;
    try { saved = localStorage.getItem(KEY); } catch (e) { return; }       // storage off: keep the choice for this page
    mode = saved === "light" || saved === "dark" ? saved : "auto";
  }
  function apply() { root.dataset.theme = wall ? "dark" : mode === "auto" ? (device.matches ? "dark" : "light") : mode; }
  function setWall(on, opacity) {
    wall = Boolean(on) && root.dataset.scene !== "own";
    root.classList.toggle("hsh-wall", wall);
    if (opacity != null) root.style.setProperty("--hsh-panel-alpha", String(opacity));
    apply();
  }
  function refresh() { read(); apply(); }

  window.HSH = Object.assign(window.HSH || {}, {
    theme: {
      get: () => mode,
      set(next) {
        mode = next === "light" || next === "dark" ? next : "auto";
        try { if (mode === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, mode); } catch (e) { /* storage off */ }
        apply();
      },
      wall: setWall,
    },
  });

  refresh();
  try {                                                                  // this device's wallpaper, before first paint
    const look = JSON.parse(localStorage.getItem("hsh.appearance") || "null");
    if (look && look.wallpaper && look.wallpaper !== "plain") setWall(true, look.opacity);
  } catch (e) { /* storage off */ }
  device.addEventListener("change", apply);
  addEventListener("storage", (e) => { if (e.key === KEY || e.key === null) refresh(); });      // changed in another tab
  addEventListener("pageshow", (e) => { if (e.persisted) refresh(); });                         // came back with the Back button
})();
