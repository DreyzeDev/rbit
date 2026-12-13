// rbit desktop renderer: connects to `rbit serve` HTTP/NDJSON API.
// Layout: sidebar with sessions (name + status), a calm session column with the agent's steps
// collapsed into one line, an inline approval card, review and settings on their own screens,
// and Bit, the mascot, sitting on top of the composer.
const isElectron = Boolean(window.rbit);
let rbitCfg = window.rbit || {
  port: Number(window.location.port) || 8337,
  workspace: "",
  token: "",
};
const IS_MAC = /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || "");
const MOD = IS_MAC ? "⌘" : "Ctrl";

// In Electron the page is a file:// document and the backend is on loopback; when `rbit serve`
// itself serves this page, talk to the origin that served it (works for localhost and LAN names).
function baseUrl() {
  if (!isElectron && window.location.protocol.startsWith("http")) return window.location.origin;
  return `http://127.0.0.1:${rbitCfg.port || 8337}`;
}
function authHeaders() {
  return rbitCfg.token ? { Authorization: `Bearer ${rbitCfg.token}` } : {};
}

let sessionId = null;
let sessions = [];
let busy = false;
let turnAbort = null; // AbortController of the running turn (stops it even before a session id exists)
let backendOk = true;
let runningSessionId = null; // the session the running turn belongs to
let runningTitle = ""; // what a brand-new session is shown as until the backend names it
const sessionMarks = new Map(); // id -> "done": finished while you were elsewhere
let lastCfg = null;
let lastUsage = null;
let lastVcs = null;
let modelList = [];
let agentList = [];

const $ = (id) => document.getElementById(id);
const appEl = $("app");
const feed = $("feed");
const promptEl = $("prompt");
const sendBtn = $("send");
const stopBtn = $("stop-btn");
const sessionsList = $("sessions-list");
const sandboxPill = $("sandbox-pill");
const sandboxLabel = $("sandbox-label");
const gitBranchEl = $("git-branch");
const crumbNameEl = $("crumb-name");
const crumbPathEl = $("crumb-path");
const sessionTitleEl = $("session-title");
const bannerEl = $("banner");
const approvalEl = $("approval");
const bitEl = $("bit");
const modelChip = $("model-chip");
const modelMenu = $("model-menu");
const plusBtn = $("plus-btn");
const plusMenu = $("plus-menu");
const modeChip = $("mode-chip");
const micBtn = $("mic-btn");
const toastEl = $("toast");

function store(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {}
}
function load(key) {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
}

// Preferences kept on this machine.
const prefs = {
  get theme() { return load("rbit.theme") || "system"; },
  get sendKey() { return load("rbit.sendKey") || "enter"; },
  get bitShown() { return load("rbit.bit") !== "off"; },
  get bitAnimated() { return load("rbit.bitAnim") !== "off"; },
};
let currentModel = load("rbit.model");
let currentEffort = load("rbit.effort") || "auto";
let currentMode = load("rbit.mode") || "build";

function esc(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
function plural(n, one, few, many) {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b > 1 && b < 5) return few;
  if (b === 1) return one;
  return many;
}
let toastTimer = null;
function toast(text) {
  toastEl.textContent = text;
  toastEl.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toastEl.hidden = true), 2600);
}

// ---- Theme ----
const darkQuery = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
function applyTheme() {
  const pref = prefs.theme;
  const dark = pref === "dark" || (pref === "system" && (!darkQuery || darkQuery.matches));
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
darkQuery?.addEventListener?.("change", applyTheme);

// ---- Bit, the mascot: pixel head with an antenna, legs hanging over the composer edge ----
function bitSvg() {
  // 14 x 18 pixel grid; the head ends at y = 13, which is where the composer border is.
  return (
    '<svg viewBox="0 0 14 18" xmlns="http://www.w3.org/2000/svg">' +
    '<g class="leg-l"><rect x="4" y="12" width="2" height="5" fill="#b8714a"/><rect x="3.5" y="16" width="3" height="1.5" fill="#9a5c3a"/></g>' +
    '<g class="leg-r"><rect x="8" y="12" width="2" height="5" fill="#b8714a"/><rect x="7.5" y="16" width="3" height="1.5" fill="#9a5c3a"/></g>' +
    '<g class="body">' +
    '<rect class="tip" x="6" y="0" width="2" height="2" fill="#ffe27a"/>' +
    '<rect x="6.5" y="2" width="1" height="2" fill="#b8714a"/>' +
    '<rect x="0.5" y="7" width="1.5" height="3" rx="0.4" fill="#d98a5c"/>' +
    '<rect x="12" y="6" width="1.5" height="3" rx="0.4" fill="#d98a5c"/>' +
    '<rect x="2" y="4" width="10" height="9" rx="1.6" fill="#f7b385"/>' +
    '<rect x="10.4" y="5" width="1.6" height="7.2" fill="#e49a6c"/>' +
    '<g class="eyes"><g class="pupils">' +
    '<rect x="4" y="7" width="1.6" height="1.6" fill="#1b1310"/><rect x="8.4" y="7" width="1.6" height="1.6" fill="#1b1310"/>' +
    '<rect x="4" y="7" width="0.6" height="0.6" fill="#fff"/><rect x="8.4" y="7" width="0.6" height="0.6" fill="#fff"/>' +
    "</g></g>" +
    '<rect x="3" y="9.4" width="1.4" height="0.9" fill="#f08a8a"/><rect x="9.6" y="9.4" width="1.4" height="0.9" fill="#f08a8a"/>' +
    '<rect x="6" y="10" width="2" height="0.8" fill="#3a2418"/>' +
    '<g class="alert"><rect x="13.6" y="0.6" width="1" height="2.4"/><rect x="13.6" y="3.6" width="1" height="1"/></g>' +
    "</g></svg>"
  );
}
let bitHappyTimer = null;
function setBit(state) {
  clearTimeout(bitHappyTimer);
  bitEl.dataset.state = state;
  if (state === "happy") bitHappyTimer = setTimeout(() => (bitEl.dataset.state = "idle"), 1800);
}
function applyBitPrefs() {
  document.body.classList.toggle("bit-off", !prefs.bitShown);
  document.body.classList.toggle("bit-still", !prefs.bitAnimated);
}
bitEl.innerHTML = bitSvg();

// ---- Markdown (small, safe subset: everything is escaped first) ----
function inline(text) {
  // Code spans and link targets are parked first: emphasis rules must not rewrite them.
  const parked = [];
  const park = (html) => `\u0001${parked.push(html) - 1}\u0001`;
  let out = text.replace(/\u0001/g, "");
  out = out.replace(/`([^`\n]+)`/g, (_m, code) => park(`<code>${code}</code>`));
  out = out.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, label, url) =>
    park(`<a href="${url}" target="_blank" rel="noopener noreferrer">${label.replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")}</a>`)
  );
  out = out.replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
  out = out.replace(/(^|[^*\w])\*([^*\s][^*\n]*?)\*(?![*\w])/g, "$1<i>$2</i>");
  out = out.replace(/(^|[^\w_])_([^_\s][^_\n]*?)_(?![\w_])/g, "$1<i>$2</i>");
  // (Only http(s) links are parked above; the text is already escaped, so it cannot carry markup.)
  // Restore until stable: a link label can contain a parked code span.
  for (let pass = 0; pass < 3 && out.includes("\u0001"); pass++) {
    out = out.replace(/\u0001(\d+)\u0001/g, (m, i) => parked[Number(i)] ?? m);
  }
  return out;
}

function md(text) {
  const codeBlocks = [];
  const source = esc(String(text).replace(/\u0000/g, "")).replace(/```([a-zA-Z0-9_+-]*)[^\n]*\n([\s\S]*?)(?:```|$)/g, (_m, lang, code) => {
    const id = codeBlocks.length;
    codeBlocks.push(
      `<div class="code-wrap"><div class="code-head"><span>${lang || "code"}</span>` +
        `<button type="button" class="copy-btn" aria-label="Скопировать код">Копировать</button></div>` +
        `<pre><code>${code}</code></pre></div>`
    );
    return `\u0000${id}\u0000`;
  });

  const html = [];
  let list = null; // "ul" | "ol"
  let para = [];
  const flushPara = () => {
    if (para.length) html.push(`<p>${para.map(inline).join("<br>")}</p>`);
    para = [];
  };
  const closeList = () => {
    if (list) html.push(`</${list}>`);
    list = null;
  };
  for (const line of source.split("\n")) {
    let m;
    if (/^\u0000\d+\u0000$/.test(line.trim())) {
      flushPara();
      closeList();
      html.push(line.trim());
    } else if ((m = line.match(/^(#{1,4})\s+(.*)$/))) {
      flushPara();
      closeList();
      html.push(`<h${m[1].length + 2}>${inline(m[2])}</h${m[1].length + 2}>`);
    } else if ((m = line.match(/^\s*[-*+]\s+(.*)$/))) {
      flushPara();
      if (list !== "ul") {
        closeList();
        html.push("<ul>");
        list = "ul";
      }
      html.push(`<li>${inline(m[1])}</li>`);
    } else if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
      flushPara();
      if (list !== "ol") {
        closeList();
        html.push("<ol>");
        list = "ol";
      }
      html.push(`<li>${inline(m[1])}</li>`);
    } else if ((m = line.match(/^&gt;\s?(.*)$/))) {
      flushPara();
      closeList();
      html.push(`<blockquote>${inline(m[1])}</blockquote>`);
    } else if (!line.trim()) {
      flushPara();
      closeList();
    } else {
      closeList();
      para.push(line);
    }
  }
  flushPara();
  closeList();
  // Placeholders may sit inside a paragraph if the model glued text to a fence.
  return html.join("").replace(/\u0000(\d+)\u0000/g, (_m, i) => codeBlocks[Number(i)] || "");
}


feed.addEventListener("click", (e) => {
  const idea = e.target.closest("[data-idea]");
  if (idea) {
    promptEl.value = idea.dataset.idea;
    autosize();
    promptEl.focus();
    return;
  }
  const btn = e.target.closest(".copy-btn");
  if (!btn) return;
  const code = btn.closest(".code-wrap")?.querySelector("pre code")?.textContent || "";
  navigator.clipboard
    ?.writeText(code)
    .then(() => {
      btn.textContent = "Скопировано";
      setTimeout(() => {
        btn.textContent = "Копировать";
      }, 1200);
    })
    .catch(() => {
      btn.textContent = "Не вышло";
      setTimeout(() => {
        btn.textContent = "Копировать";
      }, 1500);
    });
});

// ---- Feed helpers ----
function stick() {
  feed.scrollTop = feed.scrollHeight;
}
function clearHero() {
  feed.querySelector(".home-hero")?.remove();
}

function addMsg(role, text) {
  clearHero();
  const div = document.createElement("div");
  div.className = `msg ${role}`;
  if (role === "assistant") div.innerHTML = md(text);
  else {
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    div.appendChild(bubble);
  }
  feed.appendChild(div);
  stick();
  return div;
}

function addNote(text, cls = "notice") {
  clearHero();
  const div = document.createElement("div");
  div.className = cls;
  if (cls.includes("error")) div.setAttribute("role", "alert");
  div.textContent = text;
  feed.appendChild(div);
  stick();
  return div;
}

const TOOL_LABELS = {
  read: "Читаю",
  write: "Пишу файл",
  edit: "Правлю",
  multi_edit: "Правлю",
  apply_patch: "Применяю патч",
  bash: "Команда",
  shell: "Команда",
  terminal: "Терминал",
  glob: "Ищу файлы",
  grep: "Ищу в коде",
  list: "Смотрю папку",
  ls: "Смотрю папку",
  webfetch: "Открываю страницу",
  websearch: "Ищу в сети",
  todo: "План",
  todowrite: "План",
};
function toolLabel(name) {
  return TOOL_LABELS[String(name || "").toLowerCase()] || name || "Инструмент";
}
function toolSummary(args) {
  const a = args || {};
  const key = a.command || a.filePath || a.file_path || a.path || a.pattern || a.url || a.query;
  return String(key !== undefined ? key : JSON.stringify(a)).slice(0, 140);
}
function isMutating(rec) {
  return Boolean(rec.diff) || /^(write|edit|multi_edit|apply_patch|notebook)$/i.test(String(rec.name || ""));
}

// The agent's steps: one quiet line ("Работаю · Читаю app.js"), expandable into the tool calls.
function stepsGroup(state = "running") {
  clearHero();
  const group = document.createElement("details");
  group.className = "steps";
  group.dataset.state = state;
  group.innerHTML =
    '<summary><span class="steps-icon" aria-hidden="true"></span><span class="steps-text"></span>' +
    '<svg class="steps-chev" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg></summary>' +
    '<div class="steps-list"></div>';
  feed.appendChild(group);
  stick();
  return group;
}
function refreshSteps(group, lastRec) {
  const cards = group.querySelectorAll(".toolcall");
  const n = cards.length;
  const failed = [...cards].some((c) => c.dataset.status === "error" || c.dataset.status === "denied");
  const text = group.querySelector(".steps-text");
  if (group.dataset.state === "running" && lastRec) {
    text.textContent = `${toolLabel(lastRec.name)} · ${toolSummary(lastRec.arguments)}`;
  } else {
    group.dataset.state = failed ? "error" : "done";
    text.textContent = `${n} ${plural(n, "шаг", "шага", "шагов")}` + (failed ? " · есть ошибка" : "");
  }
}
function finishSteps(group) {
  if (!group) return;
  group.dataset.state = "done";
  refreshSteps(group);
}

// A tool card inside a steps group: header (name, summary, status) plus an expandable output/diff.
function toolCard(rec, group) {
  const card = document.createElement("details");
  card.className = "toolcall";
  card.dataset.id = rec.id || "";
  card.innerHTML =
    `<summary><span class="tool-status" aria-hidden="true"></span><b>${esc(toolLabel(rec.name))}</b>` +
    `<span class="tool-args">${esc(toolSummary(rec.arguments))}</span><span class="tool-meta"></span></summary>` +
    `<pre class="tool-out"></pre>`;
  (group || stepsGroup("done")).querySelector(".steps-list").appendChild(card);
  updateToolCard(card, rec);
  stick();
  return card;
}

function updateToolCard(card, rec) {
  const status = rec.status || "running";
  card.dataset.status = status;
  card.querySelector(".tool-status").textContent = status === "running" ? "…" : status === "success" ? "✓" : "✕";
  const parts = [];
  if (status === "error") parts.push("ошибка");
  if (status === "denied") parts.push("отклонено");
  if (rec.duration_ms) parts.push(`${(rec.duration_ms / 1000).toFixed(1)} с`);
  card.querySelector(".tool-meta").textContent = parts.join(" · ");
  const body = [rec.summary, rec.diff, rec.output].filter(Boolean).join("\n\n");
  const out = card.querySelector(".tool-out");
  out.textContent = body.slice(0, 20000);
  out.hidden = !body;
  if (status === "error" || status === "denied") {
    const group = card.closest(".steps");
    if (group) group.open = true;
  }
}

// ---- Review data (git diff of the workspace) ----
function parseDiff(text) {
  const files = [];
  let cur = null;
  for (const line of String(text || "").replace(/\n$/, "").split("\n")) {
    const m = line.match(/^diff --git a\/(.+?) b\/(.+)$/);
    if (m) {
      cur = { path: m[2], lines: [], add: 0, del: 0 };
      files.push(cur);
      continue;
    }
    if (!cur) continue;
    if (/^(index |--- |\+\+\+ |new file mode|deleted file mode|similarity |rename |old mode|new mode)/.test(line)) continue;
    if (line.startsWith("+")) cur.add++;
    else if (line.startsWith("-")) cur.del++;
    cur.lines.push(line);
  }
  return files;
}
async function fetchVcs() {
  try {
    const res = await api("/v1/vcs/status");
    if (!res.ok) return null;
    lastVcs = await res.json();
    return lastVcs;
  } catch {
    return null;
  }
}
async function addChangesRow() {
  const vcs = await fetchVcs();
  const files = parseDiff(vcs && vcs.diff);
  if (!files.length) return;
  const add = files.reduce((n, f) => n + f.add, 0);
  const del = files.reduce((n, f) => n + f.del, 0);
  const row = document.createElement("button");
  row.type = "button";
  row.className = "changes";
  row.innerHTML =
    '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/></svg>' +
    `<span class="ch-title">Изменено ${files.length} ${plural(files.length, "файл", "файла", "файлов")}</span>` +
    `<span class="ch-add">+${add}</span><span class="ch-del">−${del}</span><span class="ch-open">Ревью →</span>`;
  row.onclick = () => openReview();
  feed.appendChild(row);
  stick();
}

function setHome() {
  document.body.classList.add("home");
  const folder = crumbNameEl.textContent || "проект";
  feed.innerHTML =
    '<div class="home-hero"><h1>Над чем поработаем?</h1>' +
    `<p>Папка ${esc(folder)}</p>` +
    '<div class="home-ideas">' +
    '<button type="button" data-idea="Найди и почини падающие тесты">Почини тесты</button>' +
    '<button type="button" data-idea="Объясни, как устроен этот проект">Объясни проект</button>' +
    '<button type="button" data-idea="Проверь последние изменения и найди ошибки">Проверь изменения</button>' +
    "</div></div>";
  sessionTitleEl.textContent = "Новая сессия";
}

// ---- Sessions (sidebar) ----
function statusOf(id) {
  if (busy && id === runningSessionId) return approvalActive ? "waiting" : "working";
  return sessionMarks.get(id) || "";
}
function statusHtml(st) {
  if (st === "waiting") return '<span class="sess-status waiting"><span class="pulse"></span>ждёт тебя</span>';
  if (st === "working") return '<span class="sess-status working"><span class="pulse"></span>работает</span>';
  if (st === "done") return '<span class="sess-status">готово</span>';
  return "";
}
function renderTabs() {
  // The window title and the top bar follow the open session.
  const current = sessions.find((s) => s.id === sessionId);
  if (sessionId !== null) sessionTitleEl.textContent = (current && current.title) || "Сессия";
  document.title = current && current.title ? `${current.title} · rbit` : "rbit";
}
function renderSessionsPanel() {
  sessionsList.innerHTML = "";
  if (!sessions.length) {
    sessionsList.innerHTML = '<div class="side-empty">Пока пусто</div>';
    return;
  }
  for (const s of sessions) {
    const row = document.createElement("div");
    row.className = "sess" + (s.id === sessionId ? " active" : "");
    const open = document.createElement("button");
    open.type = "button";
    open.className = "sess-open";
    open.setAttribute("aria-current", String(s.id === sessionId));
    open.title = s.title || s.id;
    open.innerHTML = `<span class="sess-name">${esc(s.title || s.id)}</span>` + statusHtml(statusOf(s.id));
    open.onclick = () => loadSession(s.id);
    const del = document.createElement("button");
    del.type = "button";
    del.className = "icon-btn del";
    del.title = "Удалить сессию";
    del.setAttribute("aria-label", `Удалить сессию ${s.title || s.id}`);
    del.innerHTML =
      '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M18 6L6 18M6 6l12 12"/></svg>';
    del.onclick = () => deleteSession(s);
    row.append(open, del);
    sessionsList.appendChild(row);
  }
  // A session started by the running turn is not in the list yet: show it on top while it works.
  if (busy && !sessions.some((s) => s.id === runningSessionId)) {
    const row = document.createElement("div");
    row.className = "sess active";
    row.innerHTML =
      `<span class="sess-open"><span class="sess-name">${esc(runningTitle || "Новая сессия")}</span>` +
      `${statusHtml(approvalActive ? "waiting" : "working")}</span>`;
    sessionsList.querySelector(".side-empty")?.remove();
    sessionsList.prepend(row);
  }
}

async function deleteSession(s) {
  if (busy) return;
  if (!window.confirm(`Удалить сессию «${s.title || s.id}»? Это нельзя отменить.`)) return;
  try {
    const res = await fetch(`${baseUrl()}/v1/sessions/${encodeURIComponent(s.id)}`, {
      method: "DELETE",
      headers: authHeaders(),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    sessionMarks.delete(s.id);
    if (sessionId === s.id) {
      sessionId = null;
      setHome();
    }
    await refreshSessions();
    if (currentSection === "archive" && !$("settings").hidden) renderSettings();
  } catch (err) {
    showBanner(`Не получилось удалить сессию: ${err.message || err}`);
  }
}

// ---- Backend status / banner ----
let bannerIsBackend = false; // a retry banner is a backend-availability one; others are left alone
function showBanner(text, retry = false) {
  bannerIsBackend = retry;
  bannerEl.textContent = "";
  const span = document.createElement("span");
  span.textContent = text;
  bannerEl.appendChild(span);
  if (!retry) {
    // Non-backend notices (a failed delete, a 401) must be dismissable: nothing else clears them.
    const close = document.createElement("button");
    close.type = "button";
    close.textContent = "Закрыть";
    close.onclick = hideBanner;
    bannerEl.appendChild(close);
  }
  if (retry) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.textContent = "Повторить";
    btn.onclick = () => {
      hideBanner();
      refreshSessions();
      refreshMetadata();
    };
    bannerEl.appendChild(btn);
  }
  bannerEl.hidden = false;
}
function hideBanner() {
  bannerEl.hidden = true;
  bannerEl.textContent = "";
}
function setBackend(ok) {
  if (ok === backendOk && (ok ? !(bannerIsBackend && !bannerEl.hidden) : bannerIsBackend && !bannerEl.hidden)) return;
  backendOk = ok;
  if (ok) {
    if (bannerIsBackend) hideBanner();
  } else {
    sandboxLabel.textContent = "Нет связи с бэкендом";
    sandboxPill.className = "quiet-chip off";
    showBanner("Не могу достучаться до бэкенда rbit. Запущен ли `rbit serve`?", true);
  }
}

async function api(path, options = {}) {
  const res = await fetch(`${baseUrl()}${path}`, {
    ...options,
    headers: { ...authHeaders(), ...(options.headers || {}) },
  });
  if (res.status === 401) {
    setBackend(true);
    showBanner("Бэкенд не принял ключ доступа (401). Перезапусти приложение.");
    throw new Error("unauthorized");
  }
  return res;
}

async function refreshSessions() {
  try {
    const res = await api("/v1/sessions");
    if (!res.ok) return;
    setBackend(true);
    const data = await res.json();
    sessions = data.sessions || [];
    renderTabs();
    renderSessionsPanel();
  } catch (err) {
    if (String(err.message) !== "unauthorized") setBackend(false);
  }
}

const SANDBOX_TEXT = {
  strict: "Песочница: строгая",
  auto: "Песочница: авто",
  off: "Песочница выключена",
};
async function refreshMetadata() {
  const get = (p) => api(p).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  const [status, cfg, vcs, models, usage, agents] = await Promise.all([
    get("/v1/status"),
    get("/v1/config"),
    get("/v1/vcs/status"),
    get("/v1/models"),
    get("/v1/usage"),
    get("/v1/agents"),
  ]);
  if (!status && !cfg) return;

  if (cfg) {
    lastCfg = cfg;
    const sbMode = String(cfg.shell_sandbox || "off").toLowerCase();
    sandboxLabel.textContent = SANDBOX_TEXT[sbMode] || `Песочница: ${sbMode}`;
    sandboxPill.className = "quiet-chip " + (sbMode === "off" ? "off" : "ok");
    sandboxPill.title =
      sbMode === "off"
        ? "Песочница ОС выключена: команды работают с полными правами (перед каждой rbit спросит тебя)"
        : "Команды агента идут внутри песочницы ОС";
  } else {
    sandboxLabel.textContent = "Бэкенд готов";
    sandboxPill.className = "quiet-chip ok";
  }

  if (vcs) {
    lastVcs = vcs;
    gitBranchEl.textContent = vcs.branch || (vcs.is_git ? "без ветки" : "нет git");
  }

  if (agents && Array.isArray(agents.agents) && agents.agents.length) {
    agentList = agents.agents;
    if (!agentList.some((a) => a.name === currentMode)) currentMode = "build";
  } else if (!agentList.length) {
    agentList = [
      { name: "build", title: "Build", description: "Пишет и правит код" },
      { name: "plan", title: "Plan", description: "Только план, без правок" },
    ];
  }
  renderModeChip();

  if (models && !busy) {
    const list = (models.models || []).map((m) => (typeof m === "string" ? { id: m, name: m } : m));
    modelList = list;
    const saved = currentModel || models.current || "";
    currentModel = list.some((m) => m.id === saved) ? saved : list.length ? list[0].id : "";
    if (!load("rbit.effort") && models.effort) currentEffort = models.effort;
    renderModelChip();
  }

  if (usage) lastUsage = usage;
}

function updateWorkspaceCrumbs() {
  const ws = rbitCfg.workspace || "";
  crumbPathEl.textContent = "";
  crumbPathEl.title = ws;
  const parts = ws.replace(/\\/g, "/").split("/").filter(Boolean);
  crumbNameEl.textContent = parts.length ? parts[parts.length - 1] : "Папка";
  crumbNameEl.parentElement.title = ws ? `${ws}\nСменить папку проекта` : "Сменить папку проекта";
}
function updateCrumbSub() {
  const branch = lastVcs && lastVcs.branch ? ` · ${lastVcs.branch}` : "";
  crumbPathEl.textContent = (crumbNameEl.textContent || "") + branch;
}

async function loadSession(id) {
  if (busy) return;
  showView("chat");
  try {
    const res = await api(`/v1/sessions/${encodeURIComponent(id)}`);
    if (!res.ok) throw new Error(String(res.status));
    const data = await res.json();
    sessionId = data.id;
    sessionMarks.delete(data.id);
    document.body.classList.remove("home");
    feed.innerHTML = "";
    let group = null;
    for (const m of data.messages || []) {
      if (m.role === "user") {
        finishSteps(group);
        group = null;
        addMsg("user", m.content || "");
        continue;
      }
      for (const call of m.tool_calls || []) {
        if (!group) group = stepsGroup("done");
        toolCard(call, group);
      }
      if (m.content) {
        finishSteps(group);
        group = null;
        addMsg("assistant", m.content);
      }
    }
    finishSteps(group);
    updateCrumbSub();
    renderTabs();
    renderSessionsPanel();
  } catch {
    addNote("Не получилось открыть сессию.", "notice error");
  }
}

// ---- Sidebar ----
function setSidebar(shown) {
  appEl.classList.toggle("side-hidden", !shown);
  store("rbit.sidebar", shown ? "on" : "off");
  $("sidebar-show").setAttribute("aria-expanded", String(shown));
}
$("sidebar-hide").onclick = () => setSidebar(false);
$("sidebar-show").onclick = () => setSidebar(true);
function toggleSidebar() {
  setSidebar(appEl.classList.contains("side-hidden"));
}

$("new-session").onclick = newSession;
function newSession() {
  if (busy) return;
  showView("chat");
  sessionId = null;
  setHome();
  renderTabs();
  renderSessionsPanel();
  promptEl.focus();
}

async function switchWorkspace() {
  if (busy || !window.rbit?.selectWorkspace) {
    if (!window.rbit?.selectWorkspace) toast("Папку можно сменить только в приложении");
    return;
  }
  const nextCfg = await window.rbit.selectWorkspace();
  if (!nextCfg) return;
  rbitCfg = nextCfg;
  sessionId = null;
  sessionMarks.clear();
  updateWorkspaceCrumbs();
  setHome();
  if (!nextCfg.ready) showBanner("Бэкенд не запустился в выбранной папке.", true);
  else if (bannerIsBackend) hideBanner();
  await refreshSessions();
  await refreshMetadata();
}
$("btn-workspace").onclick = switchWorkspace;

async function abortTurn() {
  if (!busy) return;
  try {
    if (sessionId) {
      await api(`/v1/sessions/${encodeURIComponent(sessionId)}/abort`, { method: "POST" });
    }
    addNote("Остановлено.", "notice");
  } catch {
    addNote("Бэкенд не ответил на остановку, отключаюсь от хода.", "notice error");
  } finally {
    turnAbort?.abort(); // always detach, and it also covers a turn whose session id has not arrived yet
  }
}
stopBtn.onclick = abortTurn;

// ---- Composer menus: "+" (mode, folder) and the model chip (model + effort) ----
const EFFORTS = [
  { id: "auto", name: "Авто", hint: "rbit сам решает, сколько думать" },
  { id: "low", name: "Низкое", hint: "Быстро, для простых правок" },
  { id: "medium", name: "Среднее", hint: "Баланс скорости и качества" },
  { id: "high", name: "Высокое", hint: "Дольше думает над сложным" },
];
function modelName(id) {
  const m = modelList.find((x) => x.id === id);
  return (m && (m.name || m.id)) || id || "Модель по умолчанию";
}
function renderModelChip() {
  $("model-chip-name").textContent = modelName(currentModel);
  $("effort-bars").dataset.level = currentEffort;
  const effort = EFFORTS.find((e) => e.id === currentEffort);
  modelChip.title = `${modelName(currentModel)} · усилие: ${effort ? effort.name.toLowerCase() : currentEffort} (${MOD}+M)`;
}
function renderModeChip() {
  const agent = agentList.find((a) => a.name === currentMode);
  modeChip.hidden = currentMode === "build";
  modeChip.textContent = agent ? agent.title || agent.name : currentMode;
}
function closeMenus() {
  for (const [menu, btn] of [[modelMenu, modelChip], [plusMenu, plusBtn]]) {
    menu.hidden = true;
    btn.setAttribute("aria-expanded", "false");
  }
}
function openMenu(menu, btn, render) {
  const wasOpen = !menu.hidden;
  closeMenus();
  if (wasOpen) return;
  render();
  menu.hidden = false;
  btn.setAttribute("aria-expanded", "true");
  (menu.querySelector('[aria-checked="true"]') || menu.querySelector("button"))?.focus();
}
function menuItem(name, hint, checked, onPick) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "pop-item";
  b.setAttribute("role", "menuitemradio");
  b.setAttribute("aria-checked", String(Boolean(checked)));
  b.innerHTML =
    `<span class="pi-main"><span class="pi-name">${esc(name)}</span>` +
    (hint ? `<span class="pi-hint">${esc(hint)}</span>` : "") +
    '</span><svg class="pi-check" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12l5 5 9-10"/></svg>';
  b.onclick = onPick;
  return b;
}
function renderModelMenu() {
  modelMenu.innerHTML = '<div class="pop-label">Модель</div>';
  const list = modelList.length ? modelList : [{ id: "", name: "Модель по умолчанию" }];
  for (const m of list.slice(0, 12)) {
    modelMenu.appendChild(
      menuItem(m.name || m.id, m.provider || "", m.id === currentModel, () => {
        currentModel = m.id;
        store("rbit.model", m.id);
        renderModelChip();
        closeMenus();
        promptEl.focus();
      })
    );
  }
  const sep = document.createElement("div");
  sep.className = "pop-sep";
  modelMenu.appendChild(sep);
  const label = document.createElement("div");
  label.className = "pop-label";
  label.textContent = "Усилие";
  modelMenu.appendChild(label);
  const row = document.createElement("div");
  row.className = "pop-efforts";
  row.setAttribute("role", "radiogroup");
  for (const e of EFFORTS) {
    const b = document.createElement("button");
    b.type = "button";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(e.id === currentEffort));
    b.innerHTML = `<span class="effort-bars" data-level="${e.id}" aria-hidden="true"><i></i><i></i><i></i></span>${esc(e.name)}`;
    b.onclick = () => {
      currentEffort = e.id;
      store("rbit.effort", e.id);
      renderModelChip();
      renderModelMenu();
      row.querySelector(`[aria-checked="true"]`)?.focus();
      modelMenu.querySelector('.pop-efforts [aria-checked="true"]')?.focus();
    };
    row.appendChild(b);
  }
  modelMenu.appendChild(row);
  const foot = document.createElement("div");
  foot.className = "pop-foot";
  foot.textContent = (EFFORTS.find((e) => e.id === currentEffort) || EFFORTS[0]).hint;
  modelMenu.appendChild(foot);
}
function renderPlusMenu() {
  plusMenu.innerHTML = '<div class="pop-label">Режим</div>';
  for (const a of agentList) {
    plusMenu.appendChild(
      menuItem(a.title || a.name, a.description || "", a.name === currentMode, () => {
        currentMode = a.name;
        store("rbit.mode", a.name);
        renderModeChip();
        closeMenus();
        promptEl.focus();
      })
    );
  }
  const sep = document.createElement("div");
  sep.className = "pop-sep";
  plusMenu.appendChild(sep);
  const folder = menuItem("Сменить папку проекта", rbitCfg.workspace || "", false, () => {
    closeMenus();
    switchWorkspace();
  });
  folder.setAttribute("role", "menuitem");
  folder.removeAttribute("aria-checked");
  plusMenu.appendChild(folder);
}
modelChip.onclick = () => openMenu(modelMenu, modelChip, renderModelMenu);
plusBtn.onclick = () => openMenu(plusMenu, plusBtn, renderPlusMenu);
document.addEventListener("mousedown", (e) => {
  if (!e.target.closest(".menu-anchor")) closeMenus();
});
for (const menu of [modelMenu, plusMenu]) {
  menu.addEventListener("keydown", (e) => {
    const items = [...menu.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown" || e.key === "ArrowRight") {
      e.preventDefault();
      items[(i + 1) % items.length]?.focus();
    } else if (e.key === "ArrowUp" || e.key === "ArrowLeft") {
      e.preventDefault();
      items[(i - 1 + items.length) % items.length]?.focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeMenus();
      promptEl.focus();
    }
  });
}

// ---- Microphone (speech to text where the platform offers it) ----
let recognizer = null;
micBtn.onclick = () => {
  const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Rec) {
    toast("Голосовой ввод недоступен на этом устройстве");
    return;
  }
  if (recognizer) {
    recognizer.stop();
    return;
  }
  recognizer = new Rec();
  recognizer.lang = navigator.language || "ru-RU";
  recognizer.interimResults = false;
  const base = promptEl.value;
  recognizer.onresult = (e) => {
    const said = [...e.results].map((r) => r[0].transcript).join(" ").trim();
    promptEl.value = (base ? base.replace(/\s*$/, " ") : "") + said;
    autosize();
  };
  recognizer.onerror = () => toast("Голосовой ввод сейчас недоступен");
  recognizer.onend = () => {
    recognizer = null;
    micBtn.setAttribute("aria-pressed", "false");
  };
  micBtn.setAttribute("aria-pressed", "true");
  try {
    recognizer.start();
  } catch {
    recognizer = null;
    micBtn.setAttribute("aria-pressed", "false");
    toast("Голосовой ввод сейчас недоступен");
  }
};

// ---- Tool approvals: an inline card above the composer, two buttons ----
let approvalQueue = [];
let approvalActive = null;
let approvalTimer = null;

function approvalTitle(tool) {
  const t = String(tool || "").toLowerCase();
  if (!t || /^(bash|shell|terminal|command)$/.test(t)) return "Разрешить команду?";
  return `Разрешить действие «${toolLabel(tool)}»?`;
}

function enqueueApproval(ev) {
  approvalQueue.push(ev);
  if (!approvalActive) nextApproval();
}

function nextApproval() {
  const ev = approvalQueue.shift();
  if (!ev) {
    approvalActive = null;
    approvalEl.hidden = true;
    if (busy) setBit("working");
    renderSessionsPanel();
    promptEl.focus();
    return;
  }
  approvalActive = ev;
  setBit("waiting");
  renderSessionsPanel();
  const command = String(ev.input || "");
  approvalEl.innerHTML =
    `<div class="approval-card" role="alertdialog" aria-modal="true" aria-labelledby="ap-title" aria-describedby="ap-cmd">` +
    `<h2 id="ap-title" class="ap-head"><span class="dot" aria-hidden="true"></span>${esc(approvalTitle(ev.tool))}</h2>` +
    (ev.destructive ? `<p class="ap-warn">Похоже, команда что-то удаляет или перезаписывает.</p>` : "") +
    `<pre id="ap-cmd"></pre>` +
    `<div class="ap-actions">` +
    `<label class="ap-always"><input type="checkbox" id="ap-always-box" /> Больше не спрашивать про эту команду</label>` +
    `<span class="spacer"></span>` +
    `<button type="button" data-a="deny" class="btn ap-deny">Отклонить</button>` +
    `<button type="button" data-a="once" class="btn btn-primary ap-allow">Разрешить</button></div></div>`;
  approvalEl.querySelector("#ap-cmd").textContent = command;
  approvalEl.hidden = false;
  // Buttons stay disabled for a moment so a keystroke meant for the prompt cannot approve a command.
  const buttons = [...approvalEl.querySelectorAll("button")];
  const box = approvalEl.querySelector("#ap-always-box");
  box.disabled = true;
  for (const b of buttons) {
    b.disabled = b.dataset.a !== "deny";
    b.onclick = () => answerApproval(b.dataset.a === "deny" ? "deny" : box.checked ? "always" : "once");
  }
  clearTimeout(approvalTimer);
  approvalTimer = setTimeout(() => {
    buttons.forEach((b) => (b.disabled = false));
    box.disabled = false;
  }, 700);
  approvalEl.querySelector(".ap-deny").focus();
  stick();
}

async function answerApproval(action) {
  const ev = approvalActive;
  if (!ev || ev.answered) return; // a double click / double Esc must not answer (and dequeue) twice
  ev.answered = true;
  clearTimeout(approvalTimer);
  try {
    await api("/v1/approvals", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: ev.id, approved: action !== "deny", always: action === "always" }),
    });
  } catch {
    addNote("Не получилось передать ответ бэкенду.", "notice error");
  }
  nextApproval();
}

// ---- Turn ----
function setBusyUi(on) {
  sendBtn.classList.toggle("hidden", on);
  stopBtn.classList.toggle("hidden", !on);
  sendBtn.disabled = on;
}

async function send() {
  const text = promptEl.value.trim();
  if (!text || busy) return;
  busy = true;
  closeMenus();
  runningSessionId = sessionId;
  runningTitle = text.split("\n")[0].slice(0, 60);
  setBusyUi(true);
  setBit("working");
  feed.setAttribute("aria-busy", "true");
  promptEl.value = "";
  promptEl.style.height = "auto";
  if (document.body.classList.contains("home")) {
    document.body.classList.remove("home");
    feed.innerHTML = "";
    sessionTitleEl.textContent = text.slice(0, 60);
    updateCrumbSub();
  }
  addMsg("user", text);
  renderSessionsPanel();

  let thinkEl = null;
  let streamEl = null;
  let steps = null; // the steps group the next tool call joins
  let edited = false;
  let failed = false;
  const cards = new Map();
  turnAbort = new AbortController();
  try {
    const payload = { prompt: text, session_id: sessionId, agent: currentMode || "build" };
    if (currentModel) payload.model = currentModel;
    if (currentEffort) payload.effort = currentEffort;

    const res = await api("/v1/turns", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: turnAbort.signal,
    });
    if (!res.ok) {
      let detail = "";
      try {
        detail = (await res.json()).error || "";
      } catch {}
      failed = true;
      addNote(`Ошибка бэкенда: HTTP ${res.status}${detail ? ` — ${detail}` : ""}`, "notice error");
      return;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      // At EOF flush the decoder and terminate the last line: a final event without "\n" must not be lost.
      buf += done ? decoder.decode() + "\n" : decoder.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 1);
        if (!line) continue;
        let ev;
        try {
          ev = JSON.parse(line);
        } catch {
          continue;
        }
        switch (ev.type) {
          case "thinking":
            if (ev.active && !steps) thinkEl = thinkEl || addNote("Думаю", "thinking");
            else if (thinkEl) {
              thinkEl.remove();
              thinkEl = null;
            }
            break;
          case "status":
            break;
          case "tool_call":
            thinkEl?.remove();
            thinkEl = null;
            if (!steps) steps = stepsGroup("running");
            cards.set(ev.id, toolCard({ ...ev, status: "running" }, steps));
            refreshSteps(steps, ev);
            streamEl = null;
            break;
          case "tool_result": {
            if (!steps) steps = stepsGroup("running");
            const card = cards.get(ev.id) || toolCard(ev, steps);
            updateToolCard(card, ev);
            if (isMutating(ev) && ev.status !== "error" && ev.status !== "denied") edited = true;
            break;
          }
          case "tool_approval":
            enqueueApproval(ev);
            break;
          case "delta":
            thinkEl?.remove();
            thinkEl = null;
            if (steps) {
              finishSteps(steps);
              steps = null;
            }
            if (!streamEl) streamEl = addMsg("assistant", "");
            streamEl.innerHTML = md(ev.text);
            stick();
            break;
          case "session":
            sessionId = ev.session_id;
            runningSessionId = ev.session_id;
            renderTabs();
            renderSessionsPanel();
            break;
          case "message":
            if (steps) {
              finishSteps(steps);
              steps = null;
            }
            streamEl?.remove();
            streamEl = null;
            addMsg("assistant", ev.content);
            sessionId = ev.session_id;
            runningSessionId = ev.session_id;
            break;
          case "aborted":
            break;
          case "error":
            failed = true;
            addNote(ev.text || "Неизвестная ошибка", "notice error");
            break;
        }
      }
      if (done) break;
    }
  } catch (err) {
    if (err && err.name !== "AbortError" && String(err.message) !== "unauthorized") {
      failed = true;
      addNote(`Ошибка бэкенда: ${err}`, "notice error");
    }
  } finally {
    thinkEl?.remove();
    finishSteps(steps);
    approvalQueue = [];
    approvalActive = null;
    approvalEl.hidden = true;
    turnAbort = null;
    busy = false;
    const finishedId = runningSessionId;
    runningSessionId = null;
    if (finishedId && finishedId !== sessionId) sessionMarks.set(finishedId, "done");
    setBusyUi(false);
    setBit(failed ? "idle" : "happy");
    feed.removeAttribute("aria-busy");
    if (edited && !failed) await addChangesRow();
    refreshSessions();
    refreshMetadata();
  }
}

sendBtn.onclick = send;
function autosize() {
  promptEl.style.height = "auto";
  promptEl.style.height = Math.min(220, promptEl.scrollHeight) + "px";
}
promptEl.addEventListener("keydown", (e) => {
  // Enter inside an IME composition confirms the candidate, it must not send.
  if (e.key !== "Enter" || e.isComposing || e.keyCode === 229) return;
  const mod = e.ctrlKey || e.metaKey;
  if (prefs.sendKey === "mod" ? mod : !e.shiftKey && !mod) {
    e.preventDefault();
    send();
  }
});
promptEl.addEventListener("input", autosize);

// ---- Views: chat, review, settings ----
let currentView = "chat";
function showView(view) {
  currentView = view;
  $("review").hidden = view !== "review";
  $("settings").hidden = view !== "settings";
  closeMenus();
}

async function openReview() {
  showView("review");
  $("review-diff").innerHTML = '<div class="rv-empty">Загружаю изменения…</div>';
  $("review-files").innerHTML = "";
  const vcs = await fetchVcs();
  renderReview(vcs);
}
function renderReview(vcs) {
  const filesEl = $("review-files");
  const diffEl = $("review-diff");
  const files = parseDiff(vcs && vcs.diff);
  filesEl.innerHTML = "";
  diffEl.innerHTML = "";
  if (!vcs || !vcs.is_git) {
    $("review-summary").textContent = "";
    diffEl.innerHTML = '<div class="rv-empty">Эта папка не под git, показывать нечего.</div>';
    return;
  }
  if (!files.length) {
    $("review-summary").textContent = vcs.branch || "";
    diffEl.innerHTML = '<div class="rv-empty">Незакоммиченных изменений нет.</div>';
    return;
  }
  const add = files.reduce((n, f) => n + f.add, 0);
  const del = files.reduce((n, f) => n + f.del, 0);
  $("review-summary").textContent =
    `${vcs.branch ? vcs.branch + " · " : ""}${files.length} ${plural(files.length, "файл", "файла", "файлов")} · +${add} −${del}`;
  files.forEach((f, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "rv-file" + (i === 0 ? " active" : "");
    b.title = f.path;
    b.innerHTML = `<span class="rv-name">${esc(f.path)}</span><span class="rv-add">+${f.add}</span><span class="rv-del">−${f.del}</span>`;
    b.onclick = () => {
      filesEl.querySelectorAll(".rv-file").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      $(`rv-block-${i}`)?.scrollIntoView({ block: "start" });
    };
    filesEl.appendChild(b);

    const block = document.createElement("section");
    block.className = "rv-block";
    block.id = `rv-block-${i}`;
    const head = document.createElement("div");
    head.className = "rv-head";
    head.textContent = f.path;
    const lines = document.createElement("div");
    lines.className = "rv-lines";
    for (const line of f.lines.slice(0, 4000)) {
      const span = document.createElement("span");
      span.className =
        "rv-line" + (line.startsWith("+") ? " add" : line.startsWith("-") ? " del" : line.startsWith("@@") ? " hunk" : "");
      span.textContent = line || " ";
      lines.appendChild(span);
    }
    block.append(head, lines);
    diffEl.appendChild(block);
  });
  if (String(vcs.diff || "").length >= 24000) {
    const note = document.createElement("p");
    note.className = "notice";
    note.textContent = "Дифф большой, показана только его начало.";
    diffEl.appendChild(note);
  }
}
$("review-back").onclick = () => {
  showView("chat");
  promptEl.focus();
};
$("review-refresh").onclick = openReview;

// ---- Settings: Codex-style, own left menu, rows with a title, a hint and a control ----
const SECTIONS = [
  ["general", "Общие"],
  ["models", "Модели"],
  ["sandbox", "Песочница"],
  ["keys", "Клавиши"],
  ["appearance", "Внешний вид"],
  ["bit", "Бит"],
  ["instructions", "Инструкции"],
  ["archive", "Архив"],
];
let currentSection = "general";

function openSettings(section) {
  if (section) currentSection = section;
  showView("settings");
  renderSettingsNav();
  renderSettings();
  refreshMetadata().then(() => {
    if (currentView === "settings") renderSettings();
  });
}
function renderSettingsNav() {
  const nav = $("settings-sections");
  nav.innerHTML = "";
  for (const [id, name] of SECTIONS) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "set-nav-item";
    b.textContent = name;
    if (id === currentSection) b.setAttribute("aria-current", "page");
    b.onclick = () => {
      currentSection = id;
      renderSettingsNav();
      renderSettings();
    };
    nav.appendChild(b);
  }
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function row(title, hint, control) {
  const r = el("div", "set-row");
  const t = el("div", "set-text");
  t.appendChild(el("span", "set-title", title));
  if (hint) t.appendChild(el("span", "set-hint", hint));
  r.appendChild(t);
  if (control) r.appendChild(control);
  return r;
}
function group(title, rows) {
  const frag = document.createDocumentFragment();
  if (title) frag.appendChild(el("div", "set-group-title", title));
  const g = el("div", "set-group");
  for (const r of rows) g.appendChild(r);
  frag.appendChild(g);
  return frag;
}
function segmented(options, value, onPick) {
  const s = el("div", "segmented");
  s.setAttribute("role", "radiogroup");
  for (const [id, name] of options) {
    const b = el("button", "", name);
    b.type = "button";
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(id === value));
    b.onclick = () => {
      onPick(id);
      s.querySelectorAll("button").forEach((x) => x.setAttribute("aria-checked", String(x === b)));
    };
    s.appendChild(b);
  }
  return s;
}
function toggle(value, onChange) {
  const b = el("button", "switch");
  b.type = "button";
  b.setAttribute("role", "switch");
  b.setAttribute("aria-checked", String(value));
  b.onclick = () => {
    const next = b.getAttribute("aria-checked") !== "true";
    b.setAttribute("aria-checked", String(next));
    onChange(next);
  };
  return b;
}
function selectBox(options, value, onChange) {
  const s = el("select", "set-select");
  for (const [id, name] of options) {
    const o = el("option", "", name);
    o.value = id;
    s.appendChild(o);
  }
  s.value = value;
  s.onchange = () => onChange(s.value);
  return s;
}
function keys(...parts) {
  const span = el("span");
  for (const p of parts) span.appendChild(el("span", "kbd", p));
  return span;
}

function renderSettings() {
  const c = $("settings-content");
  c.innerHTML = "";
  const name = (SECTIONS.find((s) => s[0] === currentSection) || SECTIONS[0])[1];
  c.appendChild(el("h1", "", name));
  const render = SETTINGS_PAGES[currentSection] || SETTINGS_PAGES.general;
  render(c);
}

const SETTINGS_PAGES = {
  general(c) {
    c.appendChild(el("p", "lead", "Как rbit работает с тобой и с папкой проекта."));
    const folderBtn = el("button", "btn", "Сменить");
    folderBtn.type = "button";
    folderBtn.onclick = switchWorkspace;
    c.appendChild(
      group("", [
        row(
          "Отправка сообщения",
          prefs.sendKey === "mod" ? `${MOD}+Enter отправляет, Enter переносит строку` : `Enter отправляет, Shift+Enter переносит строку`,
          segmented([["enter", "Enter"], ["mod", `${MOD}+Enter`]], prefs.sendKey, (v) => {
            store("rbit.sendKey", v);
            renderSettings();
          })
        ),
        row("Папка проекта", rbitCfg.workspace || "Не выбрана", folderBtn),
      ])
    );
    const tok = Number((lastUsage && (lastUsage.tokens || lastUsage.total_tokens)) || 0);
    const cost = Number((lastUsage && (lastUsage.cost_usd_today || lastUsage.cost_usd)) || 0);
    c.appendChild(
      group("Использование", [
        row("Токены во всех сессиях", "", el("span", "set-value tabular", tok.toLocaleString("ru-RU"))),
        row("Расход сегодня", "По ценам моделей из каталога", el("span", "set-value tabular", `$${cost.toFixed(4)}`)),
      ])
    );
  },

  models(c) {
    c.appendChild(el("p", "lead", "Модель и усилие для новых сообщений. То же самое меняется в поле ввода."));
    const list = modelList.length ? modelList : [{ id: "", name: "Модель по умолчанию" }];
    c.appendChild(
      group("", [
        row(
          "Модель",
          "Какая модель отвечает",
          selectBox(list.map((m) => [m.id, m.name || m.id]), currentModel, (v) => {
            currentModel = v;
            store("rbit.model", v);
            renderModelChip();
          })
        ),
        row(
          "Усилие",
          (EFFORTS.find((e) => e.id === currentEffort) || EFFORTS[0]).hint,
          segmented(EFFORTS.map((e) => [e.id, e.name]), currentEffort, (v) => {
            currentEffort = v;
            store("rbit.effort", v);
            renderModelChip();
            renderSettings();
          })
        ),
        row(
          "Режим агента",
          "Build правит код, Plan только составляет план",
          selectBox(agentList.map((a) => [a.name, a.title || a.name]), currentMode, (v) => {
            currentMode = v;
            store("rbit.mode", v);
            renderModeChip();
          })
        ),
      ])
    );
  },

  sandbox(c) {
    c.appendChild(el("p", "lead", "Где выполняются команды агента и что ему можно."));
    const mode = String((lastCfg && lastCfg.shell_sandbox) || "off").toLowerCase();
    const pill = el(
      "span",
      "status-pill " + (mode === "off" ? "off" : "ok"),
      mode === "strict" ? "Строгая" : mode === "auto" ? "Авто" : mode === "off" ? "Выключена" : mode
    );
    const net = lastCfg && lastCfg.shell_sandbox_network === true;
    c.appendChild(
      group("", [
        row(
          "Песочница ОС",
          mode === "off"
            ? "Команды работают с правами твоего пользователя"
            : "Команды идут внутри песочницы: писать можно только в папку проекта",
          pill
        ),
        row("Сеть внутри песочницы", net ? "Разрешена" : "Закрыта", el("span", "status-pill warn", net ? "Вкл" : "Выкл")),
        row(
          "Подтверждение команд",
          "Перед каждой командой rbit спрашивает тебя. В приложении это всегда включено",
          el("span", "status-pill ok", "Всегда")
        ),
      ])
    );
    const hint = el(
      "p",
      "set-hint",
      "Режим песочницы и сеть меняются в файле .rbit/config.json в папке проекта (shell_sandbox: auto, strict или off; shell_sandbox_network: true)."
    );
    hint.classList.add("lead");
    c.appendChild(group("Как поменять", [row("Файл настроек", ".rbit/config.json", null)]));
    c.appendChild(hint);
  },

  keys(c) {
    c.appendChild(el("p", "lead", "Всё главное делается с клавиатуры."));
    c.appendChild(
      group("", [
        row("Новая сессия", "", keys(MOD, "N")),
        row("Показать или скрыть панель сессий", "", keys(MOD, "B")),
        row("Выбор модели и усилия", "", keys(MOD, "M")),
        row("Ревью изменений", "", keys(MOD, "Shift", "G")),
        row("Настройки", "", keys(MOD, ",")),
        row("Остановить агента", "", keys("Esc")),
        row("Отклонить команду", "Когда открыта карточка разрешения", keys("Esc")),
      ])
    );
  },

  appearance(c) {
    c.appendChild(el("p", "lead", "Тема приложения."));
    c.appendChild(
      group("", [
        row(
          "Тема",
          "Системная следует за настройкой ОС",
          segmented([["system", "Системная"], ["light", "Светлая"], ["dark", "Тёмная"]], prefs.theme, (v) => {
            store("rbit.theme", v);
            applyTheme();
          })
        ),
        row(
          "Панель сессий",
          "Её можно скрыть, чтобы осталась одна сессия",
          toggle(!appEl.classList.contains("side-hidden"), (v) => setSidebar(v))
        ),
      ])
    );
  },

  bit(c) {
    c.appendChild(el("p", "lead", "Бит сидит на поле ввода и показывает, что происходит: работает, ждёт тебя или закончил."));
    c.appendChild(
      group("", [
        row(
          "Показывать Бита",
          "Сидит сверху на поле ввода",
          toggle(prefs.bitShown, (v) => {
            store("rbit.bit", v ? "on" : "off");
            applyBitPrefs();
          })
        ),
        row(
          "Анимация",
          "Моргает, болтает ногами, подпрыгивает во время работы",
          toggle(prefs.bitAnimated, (v) => {
            store("rbit.bitAnim", v ? "on" : "off");
            applyBitPrefs();
          })
        ),
      ])
    );
  },

  async instructions(c) {
    c.appendChild(el("p", "lead", "Постоянные инструкции для агента в этом проекте. rbit читает их из файла AGENTS.md в корне папки."));
    const g = el("div", "set-group");
    const pre = el("pre", "set-pre", "Загружаю…");
    g.appendChild(pre);
    c.appendChild(g);
    try {
      const res = await api(`/v1/fs?path=${encodeURIComponent("AGENTS.md")}`);
      const data = res.ok ? await res.json() : null;
      pre.textContent =
        data && typeof data.content === "string" && data.content.trim()
          ? data.content
          : "В этой папке нет файла AGENTS.md. Создай его в корне проекта, и rbit будет следовать этим инструкциям.";
    } catch {
      pre.textContent = "Не получилось прочитать AGENTS.md.";
    }
  },

  archive(c) {
    c.appendChild(el("p", "lead", "Все сессии этой папки. Удалённую сессию вернуть нельзя."));
    if (!sessions.length) {
      c.appendChild(group("", [row("Сессий пока нет", "", null)]));
      return;
    }
    const rows = sessions.map((s) => {
      const actions = el("span");
      const open = el("button", "btn", "Открыть");
      open.type = "button";
      open.onclick = () => loadSession(s.id);
      const del = el("button", "btn", "Удалить");
      del.type = "button";
      del.onclick = () => deleteSession(s);
      actions.append(open, " ", del);
      const when = s.updated_at ? new Date(s.updated_at * (s.updated_at < 1e12 ? 1000 : 1)) : null;
      const hint = [
        `${s.messages || 0} ${plural(s.messages || 0, "сообщение", "сообщения", "сообщений")}`,
        when && !Number.isNaN(when.getTime()) ? when.toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" }) : "",
      ]
        .filter(Boolean)
        .join(" · ");
      return row(s.title || s.id, hint, actions);
    });
    c.appendChild(group("", rows));
  },
};
$("open-settings").onclick = () => openSettings();
$("settings-back").onclick = () => {
  showView("chat");
  promptEl.focus();
};

// ---- Keyboard ----
window.addEventListener("keydown", (e) => {
  const mod = e.ctrlKey || e.metaKey;
  if (approvalActive) {
    if (e.key === "Escape") {
      e.preventDefault();
      answerApproval("deny");
    } else if (e.key === "Tab") {
      // keep focus inside the card
      const focusable = [...approvalEl.querySelectorAll("button:not(:disabled), input:not(:disabled)")];
      if (focusable.length) {
        const i = focusable.indexOf(document.activeElement);
        e.preventDefault();
        focusable[(i + (e.shiftKey ? -1 : 1) + focusable.length) % focusable.length].focus();
      }
    }
    return;
  }
  const key = e.key.toLowerCase();
  if (mod && key === "n") {
    e.preventDefault();
    newSession();
  } else if (mod && key === "b") {
    e.preventDefault();
    toggleSidebar();
  } else if (mod && key === "m") {
    e.preventDefault();
    if (currentView !== "chat") showView("chat");
    openMenu(modelMenu, modelChip, renderModelMenu);
  } else if (mod && e.key === ",") {
    e.preventDefault();
    if (currentView === "settings") showView("chat");
    else openSettings();
  } else if (mod && e.shiftKey && key === "g") {
    e.preventDefault();
    if (currentView === "review") showView("chat");
    else openReview();
  } else if (e.key === "Escape") {
    if (!modelMenu.hidden || !plusMenu.hidden) closeMenus();
    else if (currentView !== "chat") showView("chat");
    else if (busy) abortTurn();
  }
});

// ---- Start ----
applyTheme();
applyBitPrefs();
if (load("rbit.sidebar") === "off") setSidebar(false);
updateWorkspaceCrumbs();
renderModelChip();
setHome();
if (isElectron && rbitCfg.ready === false) showBanner("Бэкенд rbit не запустился. Установлен ли Python с пакетом rbit?", true);
refreshSessions();
refreshMetadata().then(updateCrumbSub);
setInterval(() => {
  if (document.hidden) return;
  refreshSessions();
  if (!busy) refreshMetadata();
}, 15000);
