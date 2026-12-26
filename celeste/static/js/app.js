// Shared by every page: menu, light and dark, starfield (dark only), birth-place suggestions.
const menuBtn = document.querySelector(".menu");
menuBtn.onclick = () => menuBtn.setAttribute("aria-expanded", document.getElementById("nav").classList.toggle("open"));

const root = document.documentElement;
document.querySelector(".theme").onclick = () => {
  const dark = root.dataset.theme !== "dark";
  if (dark) root.dataset.theme = "dark"; else delete root.dataset.theme;
  localStorage.setItem("celeste-theme", dark ? "dark" : "light");
  dispatchEvent(new Event("themechange"));
};

(function stars() {
  const c = document.getElementById("stars"), ctx = c.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let pts = [], running = false;
  const dark = () => root.dataset.theme === "dark";
  function resize() {
    const d = devicePixelRatio;
    c.width = innerWidth * d; c.height = innerHeight * d;
    pts = Array.from({ length: Math.floor((innerWidth * innerHeight) / 7000) }, () => ({
      x: Math.random() * c.width, y: Math.random() * c.height, r: (Math.random() * 1.1 + 0.2) * d,
      p: Math.random() * 6.28, s: 0.3 + Math.random() * 0.7,
    }));
    if (still) draw(0);
  }
  function draw(t) {
    if (!dark()) { running = false; return; }
    ctx.clearRect(0, 0, c.width, c.height);
    ctx.fillStyle = "#fff";
    for (const s of pts) {
      ctx.globalAlpha = 0.2 + 0.5 * Math.abs(Math.sin(s.p + (t / 1000) * s.s));
      ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.29); ctx.fill();
    }
    if (!still) requestAnimationFrame(draw);
  }
  function begin() { if (!dark()) return; if (still) draw(0); else if (!running) { running = true; requestAnimationFrame(draw); } }
  addEventListener("resize", resize); addEventListener("themechange", begin); resize(); begin();
})();

document.querySelectorAll("input.place").forEach((input, i) => {
  const list = document.createElement("datalist");
  list.id = "places" + i; input.setAttribute("list", list.id); input.after(list);
  let timer, last = "";
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2 || [...list.options].some((o) => o.value === q)) return;
    timer = setTimeout(async () => {
      last = q;
      const res = await fetch("/api/places?q=" + encodeURIComponent(q)).catch(() => null);
      if (!res?.ok || last !== q) return;
      list.replaceChildren(...(await res.json()).map((p) => new Option(p.label, p.label)));
    }, 200);
  });
});
