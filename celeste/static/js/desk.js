// Keeps the astrologer "available" while open, and refreshes the lists when a chat request arrives.
const title = document.title;
async function reload() {
  const html = await fetch("/desk").then((r) => r.text()).catch(() => null);
  const fresh = html && new DOMParser().parseFromString(html, "text/html").getElementById("desk");
  if (fresh) document.getElementById("desk").replaceWith(fresh);
}
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/desk`);
  ws.onopen = reload;
  ws.onmessage = (e) => { if (JSON.parse(e.data).type === "request") document.title = "New chat request · Celeste"; reload(); };
  ws.onclose = (e) => { if (e.code !== 4403) setTimeout(connect, 3000); };
}
addEventListener("focus", () => { document.title = title; });
connect();
