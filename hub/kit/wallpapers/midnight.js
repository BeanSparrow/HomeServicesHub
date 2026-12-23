/* Midnight: a still, deep-blue glow with a faint dot grid. Drawn once per resize (no animation). */
(function () {
  "use strict";

  HSH.wallpaper.register({
    id: "midnight",
    name: "Midnight",
    description: "Still deep-blue glow with a faint dot grid.",
    animated: false,
    draw(ctx, w, h) {
      ctx.fillStyle = "#03050a";
      ctx.fillRect(0, 0, w, h);
      const glows = [[0.2, 0.15, "rgba(40, 70, 160, 0.45)"], [0.85, 0.8, "rgba(90, 40, 140, 0.35)"], [0.6, 0.35, "rgba(20, 110, 130, 0.25)"]];
      for (const [x, y, c] of glows) {
        const g = ctx.createRadialGradient(x * w, y * h, 0, x * w, y * h, Math.max(w, h) * 0.6);
        g.addColorStop(0, c);
        g.addColorStop(1, "rgba(0, 0, 0, 0)");
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, w, h);
      }
      ctx.fillStyle = "rgba(255, 255, 255, 0.07)";
      const step = 28;
      for (let y = step / 2; y < h; y += step) {
        for (let x = step / 2; x < w; x += step) ctx.fillRect(x, y, 1.5, 1.5);
      }
    },
  });
})();
