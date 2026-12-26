const D = JSON.parse(document.getElementById("data").textContent);
const $ = (id) => document.getElementById(id);
const log = $("log"), input = $("input"), send = $("send"), hint = $("hint"), state = $("state");
let busy = false, status = D.status, lastId = 0, ws, typingTimer, retry = 1000;

/* ---------- Messages ---------- */
const nearEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight < 120;
const toEnd = () => { log.scrollTop = log.scrollHeight; };
const md = (el, text) => { el.innerHTML = DOMPurify.sanitize(marked.parse(text)); };

function bubble(sender, text) {
  log.querySelector(".starters")?.remove();
  const mine = sender === D.role, el = document.createElement("div");
  // Only AI replies are Markdown. What people type is always shown as plain text.
  const rich = D.ai && !mine;
  el.className = `msg ${mine ? "mine" : "theirs"} ${rich ? "md" : "plain"}`;
  if (rich && text) md(el, text); else el.textContent = text;
  log.append(el); toEnd();
  return el;
}
function info(text) {
  const el = document.createElement("div"); el.className = "msg info"; el.textContent = text; log.append(el); toEnd();
}
function receive(m) {
  if (m.id <= lastId) return;
  lastId = m.id; bubble(m.sender, m.content);
}
D.messages.forEach(receive);

function refresh() {
  const open = D.ai || status === "active" || (status === "requested" && D.role === "user");
  input.disabled = !open;
  document.querySelector(".box").hidden = status === "ended" || status === "declined";
  send.disabled = !open || busy || !input.value.trim() || (!D.ai && ws?.readyState !== 1);
}

/* ---------- AI astrologers: streamed reply ---------- */
async function askAI(text) {
  busy = true; refresh(); stopSpeaking();
  bubble("user", text);
  const el = bubble("astrologer", "");
  el.innerHTML = '<span class="dots" aria-label="Writing"><i></i><i></i><i></i></span>';
  let reply = "";
  try {
    const res = await fetch(`/api/conversations/${D.id}/messages`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ content: text }) });
    if (res.status === 401) { location.href = "/login?next=" + location.pathname; return; }
    if (!res.ok && res.status !== 429 && res.status !== 409) throw 0; // 409 and 429 explain themselves
    const reader = res.body.getReader(), dec = new TextDecoder();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      const follow = nearEnd();
      reply += dec.decode(value, { stream: true }); md(el, reply);
      if (follow) toEnd();
    }
    speak(el.textContent);
  } catch {
    if (!reply) { el.textContent = "That didn't go through. Check your connection and send it again."; if (!input.value) input.value = text; }
  }
  busy = false; refresh(); input.focus();
}
if (D.ai && !D.messages.length) {
  const box = document.createElement("div"); box.className = "starters";
  for (const q of ["What stands out in my chart?", `What should I know about ${D.topics[0].toLowerCase()} right now?`, "What's the mood of this week for me?"]) {
    const b = document.createElement("button"); b.type = "button"; b.className = "btn small"; b.textContent = q; b.onclick = () => askAI(q); box.append(b);
  }
  log.append(box);
}

/* ---------- Human astrologers: live chat ---------- */
function setStatus(next) {
  const changed = next !== status; status = next;
  document.querySelectorAll("[data-when]").forEach((f) => { f.hidden = f.dataset.when !== status; });
  const user = D.role === "user";
  state.textContent = { requested: user ? "Waiting for an answer" : "Wants to chat with you", active: "Live chat", ended: "Chat ended", declined: "Not available" }[status];
  hint.textContent = { requested: user ? `You can write your question now. ${D.name} will see it when they answer.` : "Accept to start replying.", active: "", ended: "This chat has ended.", declined: user ? `${D.name} can't take this chat right now. Try someone else.` : "You declined this chat." }[status];
  if (user && (status === "ended" || status === "declined")) {
    const a = document.createElement("a"); a.href = "/astrologers"; a.textContent = "Find an astrologer"; hint.append(" ", a);
  }
  if (changed && status === "active") info(user ? `${D.name} joined the chat` : "Chat started");
  if (changed && status === "ended") info("Chat ended");
  refresh();
}
function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/chat/${D.id}?after=${lastId}`);
  ws.onopen = () => { retry = 1000; refresh(); };
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.type === "message") { hint.textContent = ""; receive(m); }
    else if (m.type === "status") setStatus(m.status);
    else if (m.type === "typing") { hint.textContent = `${D.name} is writing`; clearTimeout(typingTimer); typingTimer = setTimeout(() => { hint.textContent = ""; }, 2500); }
    else if (m.type === "error") hint.textContent = m.text;
  };
  ws.onclose = (e) => {
    refresh();
    if (e.code === 4403 || e.code === 1006 && retry > 60000) { hint.textContent = "You've been disconnected. Reload the page."; return; }
    if (status === "active" || status === "requested") hint.textContent = "Reconnecting";
    setTimeout(connect, retry); retry = Math.min(retry * 2, 15000);
  };
}

/* ---------- Composer ---------- */
let typedAt = 0;
input.addEventListener("input", () => {
  input.style.height = "auto"; input.style.height = input.scrollHeight + "px"; refresh();
  if (!D.ai && ws?.readyState === 1 && status === "active" && Date.now() - typedAt > 1500) { typedAt = Date.now(); ws.send('{"type":"typing"}'); }
});
input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("composer").requestSubmit(); } });
$("composer").onsubmit = (e) => {
  e.preventDefault();
  const text = input.value.trim();
  if (!text || send.disabled) return;
  if (D.ai) { input.value = ""; askAI(text); } else { ws.send(JSON.stringify({ type: "message", content: text })); input.value = ""; }
  input.style.height = "auto"; refresh();
};

/* ---------- Voice ---------- */
const canSpeak = D.ai && "speechSynthesis" in window;
let voiceOn = canSpeak && localStorage.getItem("celeste-voice") === "on";
function stopSpeaking() { if (canSpeak) speechSynthesis.cancel(); }
function speak(text) {
  if (!voiceOn || !text) return;
  stopSpeaking();
  // Pick the voice from the script of the reply, and prefer the better "natural" voices.
  const lang = /[\u0900-\u097F]/.test(text) ? "hi" : (navigator.language || "en").slice(0, 2);
  const voices = speechSynthesis.getVoices().filter((v) => v.lang.startsWith(lang));
  const voice = voices.find((v) => /natural|online|google/i.test(v.name)) || voices[0];
  // Sentence by sentence: Chrome cuts off long utterances.
  for (const part of text.replace(/\p{Extended_Pictographic}/gu, "").match(/[^.!?।\n]+[.!?।]*/g) || []) {
    if (!part.trim()) continue;
    const u = new SpeechSynthesisUtterance(part.trim());
    if (voice) { u.voice = voice; u.lang = voice.lang; }
    speechSynthesis.speak(u);
  }
}
if (canSpeak) {
  const b = $("voice"), draw = () => { b.setAttribute("aria-pressed", voiceOn); b.textContent = voiceOn ? "Stop reading aloud" : "Read aloud"; };
  speechSynthesis.getVoices(); b.hidden = false; draw();
  b.onclick = () => { voiceOn = !voiceOn; localStorage.setItem("celeste-voice", voiceOn ? "on" : "off"); if (!voiceOn) stopSpeaking(); draw(); };
}
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {
  const mic = $("mic"), rec = new SR(); let on = false, base = "";
  mic.hidden = false; rec.lang = navigator.language || "en-IN"; rec.interimResults = true;
  rec.onstart = () => { on = true; mic.classList.add("on"); mic.textContent = "Stop"; };
  rec.onend = () => { on = false; mic.classList.remove("on"); mic.textContent = "Speak"; input.focus(); };
  rec.onerror = (e) => { hint.textContent = { "not-allowed": "Microphone blocked. Allow it in your browser's site settings.", "no-speech": "Didn't catch that. Try again.", "audio-capture": "No microphone found." }[e.error] || "Speech input isn't working right now."; };
  rec.onresult = (e) => { input.value = (base + " " + [...e.results].map((r) => r[0].transcript).join("")).trim(); input.dispatchEvent(new Event("input")); };
  mic.onclick = () => { if (on) return rec.stop(); if (input.disabled) return; stopSpeaking(); base = input.value.trim(); rec.start(); };
}

if (!D.ai) { setStatus(D.status); connect(); }
refresh(); toEnd();
