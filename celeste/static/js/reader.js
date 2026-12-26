// Horoscope panel: switch sign or period without leaving the page.
const holder = document.querySelector(".reader").parentElement;
let latest = 0;
async function load(url, focus) {
  const turn = ++latest, old = holder.querySelector(".reader");
  old.setAttribute("aria-busy", "true");
  let html = null;
  try {
    const res = await fetch(url + (url.includes("?") ? "&" : "?") + "part=true");
    if (res.ok) html = await res.text();
  } catch { /* offline: handled below */ }
  if (turn !== latest) return; // a newer choice was made meanwhile
  if (!html) {
    old.removeAttribute("aria-busy");
    const wait = old.querySelector(".wait"); if (wait) wait.textContent = "Couldn't load this reading. Pick a sign to try again.";
    return;
  }
  const box = document.createElement("template"); box.innerHTML = html;
  old.replaceWith(box.content);
  if (focus) holder.querySelector(`.reader nav a[href="${CSS.escape(url).replace(/\\/g, "")}"]`)?.focus({ preventScroll: true });
  if (focus && location.pathname.startsWith("/horoscope")) {
    history.replaceState(null, "", url);
    const sign = holder.querySelector(".signs [aria-current]").childNodes[1].textContent.trim();
    document.querySelector("h1").firstChild.textContent = sign + " "; document.title = `${sign} horoscope · Celeste`;
  }
}
holder.addEventListener("click", (e) => {
  const a = e.target.closest(".reader nav a");
  if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault(); load(a.getAttribute("href"), true);
});
const pending = holder.querySelector("[data-load]");
if (pending) new IntersectionObserver((seen, o) => { if (seen[0].isIntersecting) { o.disconnect(); if (!latest) load(pending.dataset.load); } }, { rootMargin: "400px" }).observe(pending);
