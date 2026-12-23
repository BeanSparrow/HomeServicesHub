/* Geometric: slowly turning "whirl" fractals on black.
 *
 * Each whirl is a polygon; the next polygon's corners sit a small fraction of the way along the
 * previous one's edges, which makes a shrinking, rotating spiral. The fraction breathes over time,
 * the whole whirl turns and drifts, and the outline colour runs through the hue wheel by depth.
 * Each line is drawn twice (wide and faint, then thin and bright) with additive blending for a glow.
 */
(function () {
  "use strict";

  // Layout as fractions of the screen; r is relative to the shorter side.
  const WHIRLS = [
    { x: 0.50, y: 0.52, r: 0.62, sides: 6, spin: 0.020, hue: 190, phase: 0.0 },
    { x: 0.14, y: 0.24, r: 0.30, sides: 3, spin: -0.035, hue: 300, phase: 1.7 },
    { x: 0.87, y: 0.74, r: 0.34, sides: 4, spin: 0.028, hue: 40, phase: 3.1 },
    { x: 0.86, y: 0.16, r: 0.20, sides: 5, spin: -0.045, hue: 120, phase: 4.4 },
    { x: 0.12, y: 0.86, r: 0.22, sides: 4, spin: 0.040, hue: 260, phase: 5.6 },
  ];
  const MAX_DEPTH = 48;

  function corners(cx, cy, r, sides, angle) {
    const pts = [];
    for (let i = 0; i < sides; i++) {
      const a = angle + (i / sides) * Math.PI * 2;
      pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
    }
    return pts;
  }

  function path(ctx, pts) {
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.closePath();
  }

  function whirl(ctx, wh, w, h, t) {
    const s = Math.min(w, h);
    const cx = wh.x * w + Math.sin(t * 0.05 + wh.phase) * s * 0.03;
    const cy = wh.y * h + Math.cos(t * 0.04 + wh.phase) * s * 0.03;
    const f = 0.075 + 0.035 * Math.sin(t * 0.18 + wh.phase);   // how far along each edge the next corner sits
    let pts = corners(cx, cy, wh.r * s, wh.sides, t * wh.spin * Math.PI * 2 + wh.phase);
    for (let d = 0; d < MAX_DEPTH; d++) {
      const fade = 1 - d / MAX_DEPTH;
      const hue = (wh.hue + d * 9 + t * 14) % 360;
      path(ctx, pts);
      ctx.strokeStyle = `hsla(${hue}, 95%, 60%, ${0.10 * fade})`;
      ctx.lineWidth = 4;
      ctx.stroke();
      ctx.strokeStyle = `hsla(${hue}, 95%, 66%, ${0.75 * fade})`;
      ctx.lineWidth = 1.1;
      ctx.stroke();
      const next = pts.map((p, i) => {
        const q = pts[(i + 1) % pts.length];
        return [p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f];
      });
      if (Math.hypot(next[0][0] - cx, next[0][1] - cy) < 3) break;   // too small to see
      pts = next;
    }
  }

  HSH.wallpaper.register({
    id: "geometric",
    name: "Geometric",
    description: "Turning neon fractal whirls on black.",
    animated: true,
    draw(ctx, w, h, t) {
      ctx.globalCompositeOperation = "source-over";
      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, w, h);
      ctx.globalCompositeOperation = "lighter";
      ctx.lineJoin = "round";
      for (const wh of WHIRLS) whirl(ctx, wh, w, h, t);
      ctx.globalCompositeOperation = "source-over";
    },
  });
})();
