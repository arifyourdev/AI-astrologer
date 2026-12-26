// Column charts for the admin overview. Every value is also in the table under each chart.
const CHARTS = JSON.parse(document.getElementById("charts").textContent);
const NS = "http://www.w3.org/2000/svg";
const el = (tag, attrs, parent) => { const n = document.createElementNS(NS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); parent?.append(n); return n; };
const nice = (max) => { const p = 10 ** Math.floor(Math.log10(max)); return [1, 2, 4, 5, 10].map((m) => m * p).find((v) => v >= max); };
const short = (d) => new Date(d + "T00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" });

const tip = document.createElement("div"); tip.className = "tip"; tip.hidden = true; document.body.append(tip);

function draw(fig) {
  const { dates, series } = CHARTS[fig.dataset.chart], plot = fig.querySelector(".plot");
  plot.replaceChildren();
  const totals = dates.map((_, i) => series.reduce((sum, s) => sum + s.values[i], 0));
  if (!Math.max(...totals)) { const p = document.createElement("p"); p.className = "muted"; p.textContent = "Nothing in this period yet."; plot.append(p); return; }
  if (series.length > 1) {
    const legend = document.createElement("div"); legend.className = "legend";
    for (const s of series) { const item = document.createElement("span"), key = document.createElement("i"); key.className = "s-" + s.key; item.append(key, s.name); legend.append(item); }
    plot.append(legend);
  }
  const W = plot.clientWidth, H = 220, L = 38, B = 24, T = 10, top = Math.max(nice(Math.max(...totals)), 4), ticks = [0, top / 4, top / 2, (3 * top) / 4, top].filter(Number.isInteger);
  const y = (v) => H - B - (v / top) * (H - B - T), band = (W - L) / dates.length, bar = Math.max(2, Math.min(24, band - 2));
  const svg = el("svg", { width: W, height: H, role: "img", "aria-label": fig.querySelector("h2").textContent + ". Use the table below for exact numbers." }, plot);
  for (const t of ticks) {
    el("line", { x1: L, x2: W, y1: y(t), y2: y(t), class: "gridline" }, svg);
    el("text", { x: L - 8, y: y(t) + 4, "text-anchor": "end" }, svg).textContent = t.toLocaleString("en-IN");
  }
  const step = Math.ceil(dates.length / Math.max(2, Math.floor((W - L) / 72)));
  dates.forEach((d, i) => {
    const x = L + i * band + (band - bar) / 2, g = el("g", { class: "day" }, svg);
    el("rect", { x: L + i * band, y: T, width: band, height: H - B - T, class: "hit" }, g);
    let base = H - B;
    const parts = series.filter((s) => s.values[i]);
    parts.forEach((s, k) => {
      const last = k === parts.length - 1, h = Math.max(1, (s.values[i] / top) * (H - B - T) - (last ? 0 : 2)), r = last ? Math.min(4, bar / 2, h) : 0;
      el("path", { class: "s-" + s.key, d: `M${x} ${base}V${base - h + r}Q${x} ${base - h} ${x + r} ${base - h}H${x + bar - r}Q${x + bar} ${base - h} ${x + bar} ${base - h + r}V${base}Z` }, g);
      base -= h + 2;
    });
    if ((dates.length - 1 - i) % step === 0) el("text", { x: Math.min(x + bar / 2, W - 20), y: H - 6, "text-anchor": "middle" }, svg).textContent = short(d);
    g.addEventListener("pointerenter", () => {
      const head = document.createElement("small"); head.textContent = short(d);
      tip.replaceChildren(head, ...series.map((s) => { const row = document.createElement("div"), key = document.createElement("i"), n = document.createElement("strong"); key.className = "s-" + s.key; n.textContent = s.values[i].toLocaleString("en-IN"); row.append(key, n, " " + s.name); return row; }));
      tip.hidden = false;
      const box = g.getBoundingClientRect(), w = tip.offsetWidth;
      tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, box.left + box.width / 2 - w / 2)) + "px"; tip.style.top = Math.max(8, box.top - tip.offsetHeight - 6) + "px";
    });
    g.addEventListener("pointerleave", () => { tip.hidden = true; });
  });
}
const all = document.querySelectorAll("[data-chart]");
let width = 0;
new ResizeObserver(() => { const w = all[0].clientWidth; if (w !== width) { width = w; all.forEach(draw); } }).observe(all[0]);
addEventListener("scroll", () => { tip.hidden = true; }, { passive: true });
