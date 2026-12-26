const form = document.getElementById("chartForm"), out = document.getElementById("result"), err = form.querySelector(".error");
const vedic = form.dataset.system === "vedic";
const GLYPH = ["♈", "♉", "♊", "♋", "♌", "♍", "♎", "♏", "♐", "♑", "♒", "♓"].map((g) => g + "\uFE0E");
const SHORT = { Sun: "Su", Moon: "Mo", Mars: "Ma", Mercury: "Me", Jupiter: "Ju", Venus: "Ve", Saturn: "Sa", Rahu: "Ra", Ketu: "Ke",
  Uranus: "Ur", Neptune: "Ne", Pluto: "Pl", "North Node": "NN" };
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const LINE = "var(--chart-line)", GOLD = "var(--accent)", TEXT = "var(--text)";

// North Indian chart: houses stay put (1 at the top, then anticlockwise) and the signs move.
function northIndian(chart) {
  const at = [[200, 95], [100, 42], [42, 100], [100, 195], [42, 300], [100, 352], [200, 295], [300, 352], [358, 300], [300, 195], [358, 100], [300, 42]];
  const first = chart.ascendant ? chart.ascendant.sign_index : chart.planets.find((p) => p.name === "Moon").sign_index;
  let s = `<svg viewBox="-2 -2 404 404" role="img" aria-label="North Indian kundli chart; the table lists the same positions" font-family="Figtree, sans-serif" text-anchor="middle">
    <g fill="none" style="stroke: ${LINE}" stroke-width="1.5"><rect width="400" height="400" style="fill: var(--panel)"/><path d="M0 0L400 400M400 0L0 400M200 0L400 200L200 400L0 200Z"/></g>`;
  at.forEach(([x, y], i) => {
    const sign = (first + i) % 12;
    const names = chart.planets.filter((p) => p.sign_index === sign).map((p) => SHORT[p.name] + (p.retrograde ? "ᴿ" : ""));
    if (i === 0 && chart.ascendant) names.unshift("La");
    const rows = [];
    const per = names.length > 4 ? 3 : 2;
    for (let j = 0; j < names.length; j += per) rows.push(names.slice(j, j + per).join(" "));
    const top = y - (rows.length * 16) / 2;
    s += `<text x="${x}" y="${top + 4}" font-size="12" style="fill: ${GOLD}">${sign + 1}</text>`;
    rows.forEach((r, j) => { s += `<text x="${x}" y="${top + 20 + j * 16}" font-size="14" style="fill: ${TEXT}">${r}</text>`; });
  });
  return s + "</svg>";
}

// Western wheel: ascendant on the left, zodiac anticlockwise.
function wheel(chart) {
  const start = chart.ascendant ? chart.ascendant.lon : 0;
  const pt = (lon, r) => { const a = ((180 + lon - start) * Math.PI) / 180; return [200 + r * Math.cos(a), 200 - r * Math.sin(a)]; };
  const line = (lon, a, b, color, w = 1) => { const [x1, y1] = pt(lon, a), [x2, y2] = pt(lon, b); return `<path d="M${x1} ${y1}L${x2} ${y2}" style="stroke: ${color}" stroke-width="${w}"/>`; };
  let s = `<svg viewBox="0 0 400 400" role="img" aria-label="Birth chart wheel; the table lists the same positions" font-family="Figtree, sans-serif" text-anchor="middle" dominant-baseline="central">
    <g fill="none" style="stroke: ${LINE}" stroke-width="1.5"><circle cx="200" cy="200" r="196" style="fill: var(--panel)"/><circle cx="200" cy="200" r="158"/><circle cx="200" cy="200" r="70"/></g>`;
  for (let i = 0; i < 12; i++) {
    const [x, y] = pt(i * 30 + 15, 177);
    s += line(i * 30, 70, 196, LINE) + `<text x="${x}" y="${y}" font-size="20" style="fill: ${GOLD}" font-family="'Segoe UI Symbol', 'Noto Sans Symbols', sans-serif">${GLYPH[i]}</text>`;
  }
  if (chart.ascendant) s += line(start, 70, 196, GOLD, 2.5);
  // Planets close together step inwards so their labels don't overlap.
  const placed = [];
  for (const p of [...chart.planets].sort((a, b) => a.lon - b.lon)) {
    const near = (q) => Math.abs(((p.lon - q.lon + 540) % 360) - 180) < 11;
    const taken = placed.filter(near).map((q) => q.level);
    let level = 0; while (taken.includes(level)) level++;
    placed.push({ lon: p.lon, level });
    const [x, y] = pt(p.lon, 136 - (level % 3) * 24);
    s += line(p.lon, 153, 158, TEXT, 2) + `<text x="${x}" y="${y}" font-size="14" style="fill: ${TEXT}">${SHORT[p.name]}</text>`;
  }
  return s + "</svg>";
}

function periods(title, rows, now) {
  return `<div class="scroll"><h2>${title}</h2><table><thead><tr><th>Planet</th><th>From</th><th>Until</th></tr></thead><tbody>${rows.map((r) =>
    `<tr${now && r.start === now.start ? ' class="now"' : ""}><td>${r.lord}</td><td>${r.start}</td><td>${r.end}</td></tr>`).join("")}</tbody></table></div>`;
}

function show(c) {
  const P = Object.fromEntries(c.planets.map((p) => [p.name, p]));
  const sign = (p) => (vedic ? `${p.rashi} <small>${p.sign}</small>` : p.sign);
  const facts = vedic
    ? [["Lagna", c.ascendant && sign(c.ascendant)], ["Rashi (Moon sign)", sign(P.Moon)], ["Nakshatra", c.moon_nakshatra], ["Current dasha", c.dasha.current && `${c.dasha.current.lord}${c.dasha.current_antar ? " / " + c.dasha.current_antar.lord : ""}`]]
    : [["Sun", sign(P.Sun)], ["Moon", sign(P.Moon)], ["Rising", c.ascendant && sign(c.ascendant)]];
  const rows = [c.ascendant && { name: vedic ? "Lagna" : "Ascendant", ...c.ascendant, house: 1 }, ...c.planets].filter(Boolean);
  out.innerHTML = `
    <div class="facts-row">${facts.filter((f) => f[1]).map(([k, v]) => `<div><small>${k}</small><strong>${v}</strong></div>`).join("")}</div>
    ${c.time_known ? "" : `<p class="note">Without a birth time we can't work out your ${vedic ? "lagna" : "rising sign"} or houses, and your Moon sign may be off by one if the Moon changed signs that day.${vedic ? " This chart is drawn from the Moon, and dasha dates are approximate." : ""}</p>`}
    <div class="chartgrid"><div>${vedic ? northIndian(c) : wheel(c)}</div>
      <div class="scroll"><table><thead><tr><th>${vedic ? "Graha" : "Planet"}</th><th>${vedic ? "Rashi" : "Sign"}</th><th>Degree</th>${c.time_known ? "<th>House</th>" : ""}${vedic ? "<th>Nakshatra</th>" : ""}</tr></thead>
      <tbody>${rows.map((p) => `<tr><td>${p.name}${p.retrograde ? ' <abbr title="Retrograde">R</abbr>' : ""}</td><td>${sign(p)}</td><td>${p.degree}</td>${c.time_known ? `<td>${p.house}</td>` : ""}${vedic ? `<td>${p.nakshatra}, ${p.pada}</td>` : ""}</tr>`).join("")}</tbody></table></div></div>
    ${vedic ? `<div class="chartgrid">${periods("Vimshottari dasha", c.dasha.maha, c.dasha.current)}${c.dasha.current ? periods(`Within ${c.dasha.current.lord}`, c.dasha.antar, c.dasha.current_antar) : ""}</div>` : ""}
    <p class="muted">Calculated for ${esc(c.place)}, ${esc(c.utc)}.</p>`;
  out.hidden = false; document.getElementById("next").hidden = false;
}

async function submit(scroll) {
  const f = form.elements;
  err.hidden = true;
  const fail = (m) => { err.textContent = m; err.hidden = false; };
  if (!f.birth_date.value) return fail("Enter a birth date.");
  if (!f.birth_place.value.trim()) return fail("Enter a birth place.");
  const btn = form.querySelector("button"); btn.disabled = true;
  try {
    const res = await fetch("/api/chart", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ birth_date: f.birth_date.value, birth_time: f.birth_time.value, place: f.birth_place.value, system: form.dataset.system }) });
    const data = await res.json();
    if (!res.ok) return fail(typeof data.detail === "string" ? data.detail : "Check the birth date, time and place.");
    show(data);
    if (scroll) out.scrollIntoView({ behavior: "smooth" });
  } catch { fail("Couldn't reach the server. Check your connection and try again."); }
  finally { btn.disabled = false; }
}
form.onsubmit = (e) => { e.preventDefault(); submit(true); };
if (form.elements.birth_date.value && form.elements.birth_place.value) submit(false); // saved details
