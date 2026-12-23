/* ==========================================================================
   Home Services Hub: light or dark (served by the hub at /kit/theme.js).
   Load it in <head> without "defer", before the stylesheets, so a page never flashes the wrong colors.

   Sets <html data-theme="light|dark"> from this device's choice, or from the device's own setting on "auto".
   The choice is kept in the browser and shared by the hub and every module.
     HSH.theme.get()      "auto" | "light" | "dark"
     HSH.theme.set(mode)
   ========================================================================== */
(function () {
  "use strict";
  const KEY = "hsh-theme", root = document.documentElement, device = matchMedia("(prefers-color-scheme: dark)");
  let mode = "auto";

  function read() {
    let saved = null;
    try { saved = localStorage.getItem(KEY); } catch (e) { return; }       // storage off: keep the choice for this page
    mode = saved === "light" || saved === "dark" ? saved : "auto";
  }
  function apply() { root.dataset.theme = mode === "auto" ? (device.matches ? "dark" : "light") : mode; }
  function refresh() { read(); apply(); }

  window.HSH = Object.assign(window.HSH || {}, {
    theme: {
      get: () => mode,
      set(next) {
        mode = next === "light" || next === "dark" ? next : "auto";
        try { if (mode === "auto") localStorage.removeItem(KEY); else localStorage.setItem(KEY, mode); } catch (e) { /* storage off */ }
        apply();
      },
    },
  });

  refresh();
  device.addEventListener("change", apply);
  addEventListener("storage", (e) => { if (e.key === KEY || e.key === null) refresh(); });      // changed in another tab
  addEventListener("pageshow", (e) => { if (e.persisted) refresh(); });                         // came back with the Back button
})();
