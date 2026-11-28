/* ==========================================================================
   Home Services Hub — tiny SVG charts (served by the hub at /kit/hsh-chart.js)
   No dependencies, no build step. Load after hsh.js.

   Declarative use:
     <div class="hsh-chart" data-chart='{"type":"line","unit":"ms","series":[...]}'></div>
   then HSH.chart.render(document) (done automatically on DOMContentLoaded).

   Options
     type:   "line" | "bars"
     series: [{label, color, points: [[isoTimeOrMs, valueOrNull], ...]}]
     unit:   y-axis suffix, e.g. "ms" or "Mbps"
     height: px (default 180)
     yMin:   default 0
     bands:  [[startIso, endIso], ...]  shaded regions (e.g. outages)
     compact: true -> no axes (sparkline)
   Colours: CSS colour strings; CSS variables are fine ("var(--hsh-accent)").
   ========================================================================== */
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["var(--hsh-accent)", "#5b6cc2", "var(--hsh-warn)", "var(--hsh-crit)"];

  function s(tag, attrs, text) {
    const n = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) n.setAttribute(k, v);
    if (text != null) n.textContent = text;
    return n;
  }
  const toMs = (t) => (typeof t === "number" ? t : Date.parse(t));

  function niceMax(v) {
    if (!(v > 0)) return 1;
    const p = Math.pow(10, Math.floor(Math.log10(v)));
    // Tops chosen so the four gridlines (quarters) land on round numbers.
    for (const m of [1, 2, 4, 6, 8, 10]) if (m * p >= v) return m * p;
    return 10 * p;
  }

  function fmtX(ms, span) {
    const d = new Date(ms);
    if (span > 2 * 86400e3) return d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
    return d.toLocaleTimeString(undefined, { hour: "numeric", minute: span > 6 * 3600e3 ? undefined : "2-digit" });
  }

  function fmtY(v, unit) {
    const r = v >= 100 ? Math.round(v) : Math.round(v * 10) / 10;
    return unit ? `${r} ${unit}` : String(r);
  }

  function legend(el, series) {
    if (series.length < 2) return;
    const box = document.createElement("div");
    box.className = "hsh-legend";
    series.forEach((sr, i) => {
      const item = document.createElement("span");
      const sw = document.createElement("i");
      sw.style.background = sr.color || PALETTE[i % PALETTE.length];
      item.append(sw, document.createTextNode(sr.label || `Series ${i + 1}`));
      box.append(item);
    });
    el.append(box);
  }

  function draw(el, opts) {
    el.replaceChildren();
    const series = (opts.series || []).map((sr, i) => ({
      ...sr, color: sr.color || PALETTE[i % PALETTE.length],
      pts: (sr.points || []).map(([t, v]) => [toMs(t), v == null ? null : Number(v)]).filter(([t]) => !isNaN(t)),
    }));
    const all = series.flatMap((sr) => sr.pts);
    const vals = all.map(([, v]) => v).filter((v) => v != null);
    if (!all.length || !vals.length) {
      const empty = document.createElement("div");
      empty.className = "hsh-chart__empty";
      empty.textContent = opts.empty || "No data yet";
      el.append(empty);
      return;
    }
    legend(el, series);

    const compact = !!opts.compact;
    const W = Math.max(200, el.clientWidth || 600);
    const H = opts.height || (compact ? 48 : 180);
    const pad = compact ? { l: 2, r: 2, t: 4, b: 4 } : { l: 52, r: 12, t: 10, b: 24 };
    const tMin = opts.xMin ? toMs(opts.xMin) : Math.min(...all.map(([t]) => t));
    const tMax = opts.xMax ? toMs(opts.xMax) : Math.max(...all.map(([t]) => t));
    const span = Math.max(1, tMax - tMin);
    const yMin = opts.yMin ?? 0;
    const yMax = niceMax(Math.max(...vals));
    const x = (t) => pad.l + ((t - tMin) / span) * (W - pad.l - pad.r);
    const y = (v) => H - pad.b - ((v - yMin) / (yMax - yMin || 1)) * (H - pad.t - pad.b);

    const svg = s("svg", { width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.label || "chart" });

    for (const [a, b] of opts.bands || []) {
      const x1 = x(Math.max(toMs(a), tMin)), x2 = x(Math.min(b ? toMs(b) : tMax, tMax));
      if (x2 >= x1) {  // short outages still get a visible 3 px band
        const wBand = Math.max(3, x2 - x1);
        svg.append(s("rect", { class: "hsh-chart__band", x: (x1 + x2) / 2 - wBand / 2, y: pad.t, width: wBand, height: H - pad.t - pad.b }));
      }
    }

    if (!compact) {
      for (let i = 0; i <= 4; i++) {
        const v = yMin + ((yMax - yMin) * i) / 4, yy = y(v);
        svg.append(s("line", { class: "hsh-chart__grid", x1: pad.l, x2: W - pad.r, y1: yy, y2: yy }));
        svg.append(s("text", { class: "hsh-chart__label", x: pad.l - 8, y: yy + 4, "text-anchor": "end" }, fmtY(v, opts.unit)));
      }
      const ticks = Math.min(6, Math.max(2, Math.floor((W - pad.l - pad.r) / 110)));
      for (let i = 0; i <= ticks; i++) {
        const t = tMin + (span * i) / ticks;
        svg.append(s("text", { class: "hsh-chart__label", x: x(t), y: H - 6, "text-anchor": i === 0 ? "start" : i === ticks ? "end" : "middle" }, fmtX(t, span)));
      }
    }

    if (opts.type === "bars") {
      const n = Math.max(...series.map((sr) => sr.pts.length));
      const slot = (W - pad.l - pad.r) / Math.max(1, n);
      const bw = Math.max(2, (slot * 0.7) / series.length);
      series.forEach((sr, si) => sr.pts.forEach(([t, v], i) => {
        if (v == null) return;
        const bx = pad.l + i * slot + (slot - bw * series.length) / 2 + si * bw;
        const r = s("rect", { x: bx, y: y(v), width: bw, height: Math.max(0, y(yMin) - y(v)), rx: 2 });
        r.style.fill = sr.color;
        r.append(s("title", {}, `${new Date(t).toLocaleString()}: ${fmtY(v, opts.unit)}`));
        svg.append(r);
      }));
    } else {
      series.forEach((sr, si) => {
        // Null values break the line into segments (gaps = no data).
        let d = "", area = "", pen = false, lastX = 0;
        const base = y(yMin).toFixed(1);
        const closeArea = () => { if (pen && si === 0) area += `L${lastX},${base}Z`; };
        for (const [t, v] of sr.pts) {
          if (v == null) { closeArea(); pen = false; continue; }
          const px = x(t).toFixed(1), py = y(v).toFixed(1);
          d += `${pen ? "L" : "M"}${px},${py}`;
          if (si === 0) area += pen ? `L${px},${py}` : `M${px},${base}L${px},${py}`;
          pen = true; lastX = px;
        }
        closeArea();
        if (si === 0 && area) {
          const a = s("path", { d: area });
          a.style.fill = sr.color; a.style.opacity = "0.10";
          svg.append(a);
        }
        const p = s("path", { d, fill: "none", "stroke-width": compact ? 1.5 : 2, "stroke-linejoin": "round", "stroke-linecap": "round" });
        p.style.stroke = sr.color;
        svg.append(p);
        if (sr.pts.filter(([, v]) => v != null).length === 1) {
          const [t, v] = sr.pts.find(([, v]) => v != null);
          const c = s("circle", { cx: x(t), cy: y(v), r: 3 }); c.style.fill = sr.color; svg.append(c);
        }
      });
    }
    el.append(svg);
  }

  const observed = new WeakMap();
  const ro = "ResizeObserver" in window ? new ResizeObserver((entries) => {
    for (const e of entries) {
      const opts = observed.get(e.target);
      if (opts && Math.abs((e.target._hshW || 0) - e.contentRect.width) > 4) {
        e.target._hshW = e.contentRect.width; draw(e.target, opts);
      }
    }
  }) : null;

  function mount(el, opts) {
    observed.set(el, opts);
    el._hshW = el.clientWidth;
    draw(el, opts);
    if (ro) ro.observe(el);
  }

  function render(root) {
    (root || document).querySelectorAll("[data-chart]").forEach((el) => {
      try { mount(el, JSON.parse(el.dataset.chart)); }
      catch (e) { console.warn("bad chart config", e); }
    });
  }

  window.HSH = window.HSH || {};
  window.HSH.chart = { line: (el, o) => mount(el, { ...o, type: "line" }), bars: (el, o) => mount(el, { ...o, type: "bars" }), render };
  document.addEventListener("DOMContentLoaded", () => render(document));
})();
