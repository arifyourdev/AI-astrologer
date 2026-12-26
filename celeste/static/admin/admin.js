// Every admin page: menu on small screens, light and dark, "are you sure?" and copying links.
const root = document.documentElement, side = document.querySelector(".side"), opener = document.querySelector(".open-side");
function menu(open) {
  side.classList.toggle("open", open); opener.setAttribute("aria-expanded", open);
  (open ? side.querySelector(".close-side") : opener).focus();
}
opener.onclick = () => menu(true);
side.querySelector(".close-side").onclick = () => menu(false);
addEventListener("keydown", (e) => { if (e.key === "Escape" && side.classList.contains("open")) menu(false); });
addEventListener("click", (e) => { if (side.classList.contains("open") && !side.contains(e.target) && !opener.contains(e.target)) menu(false); });

document.querySelector(".theme").onclick = () => {
  const dark = root.dataset.theme !== "dark";
  root.dataset.theme = dark ? "dark" : "light";
  localStorage.setItem("celeste-admin-theme", root.dataset.theme);
};

const dialog = document.querySelector("dialog");
let asking = null;
addEventListener("submit", (e) => {
  const form = e.target;
  if (!form.dataset.confirm) return;
  e.preventDefault();
  asking = form;
  dialog.querySelector("p").textContent = form.dataset.confirm;
  const yes = dialog.querySelector("[value=yes]"), danger = !!form.querySelector(".danger");
  yes.textContent = form.querySelector("button").textContent;
  yes.className = "btn " + (danger ? "fill" : "gold");
  dialog.returnValue = "";
  dialog.showModal();
});
dialog.addEventListener("close", () => { if (dialog.returnValue === "yes") asking.submit(); asking = null; });

document.querySelectorAll("[data-copy]").forEach((btn) => btn.onclick = async () => {
  const input = document.getElementById(btn.dataset.copy);
  input.select();
  try { await navigator.clipboard.writeText(input.value); btn.textContent = "Copied"; } catch { btn.textContent = "Press Ctrl+C"; }
});
document.querySelectorAll("select[data-go]").forEach((s) => s.onchange = () => s.form.submit());
