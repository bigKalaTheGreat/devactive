/**
 * DevActive Analyzer Chrome Extension — Side panel logic.
 *
 * Reuses the existing DevActive FastAPI backend and authentication
 * contracts. No new backend, no new database provider, no new AI
 * provider, no duplicated inference implementation.
 */

const STORAGE = {
  TOKEN: "devactive_access_token",
  API_BASE: "devactive_api_base",
  PENDING_CODE: "devactive_pending_code",
};

const DEFAULT_API_BASE = "http://localhost:8000";

function isApprovedOrigin(urlStr) {
  try {
    const url = new URL(urlStr);
    const isLocalhost =
      url.hostname === "localhost" || url.hostname === "127.0.0.1";
    const isSecure = url.protocol === "https:";
    // Allow localhost development over http.
    if (isLocalhost && url.port === "8000") return true;
    // Allow production https origins.
    if (isSecure) return true;
    // Reject insecure http connections to non-localhost hosts.
    return false;
  } catch {
    return false;
  }
}

// DOM
const el = {
  panelSettings: document.getElementById("panelSettings"),
  panelAuth: document.getElementById("panelAuth"),
  panelAnalyzer: document.getElementById("panelAnalyzer"),
  panelResult: document.getElementById("panelResult"),
  panelHistory: document.getElementById("panelHistory"),
  msgApi: document.getElementById("msgApi"),
  msgAuth: document.getElementById("msgAuth"),
  msgAnalyzer: document.getElementById("msgAnalyzer"),
  msgAssist: document.getElementById("msgAssist"),
  inputApiBase: document.getElementById("inputApiBase"),
  inputEmail: document.getElementById("inputEmail"),
  inputPassword: document.getElementById("inputPassword"),
  inputUsername: document.getElementById("inputUsername"),
  inputVerifyToken: document.getElementById("inputVerifyToken"),
  inputCode: document.getElementById("inputCode"),
  inputLanguage: document.getElementById("inputLanguage"),
  inputInstruction: document.getElementById("inputInstruction"),
  inputEngine: document.getElementById("inputEngine"),
  inputAssist: document.getElementById("inputAssist"),
  userEmail: document.getElementById("userEmail"),
  listHistory: document.getElementById("listHistory"),
  emptyHistory: document.getElementById("emptyHistory"),
  outputResult: document.getElementById("outputResult"),
  metaResult: document.getElementById("metaResult"),
};
const btn = {
  settings: document.getElementById("btnSettings"),
  saveApi: document.getElementById("btnSaveApi"),
  cancelApi: document.getElementById("btnCancelApi"),
  login: document.getElementById("btnLogin"),
  register: document.getElementById("btnRegister"),
  verify: document.getElementById("btnVerify"),
  logout: document.getElementById("btnLogout"),
  analyze: document.getElementById("btnAnalyze"),
  clear: document.getElementById("btnClear"),
  assist: document.getElementById("btnAssist"),
};

let apiBase = DEFAULT_API_BASE;
let token = null;

// ---------- storage ----------
async function getItem(key, fallback) {
  const item = await chrome.storage.local.get(key);
  return item[key] !== undefined ? item[key] : fallback;
}
async function setItem(key, value) {
  await chrome.storage.local.set({ [key]: value });
}
async function removeItem(key) {
  await chrome.storage.local.remove(key);
}

// ---------- ui helpers ----------
function setMsg(el, text, kind) {
  if (!el) return;
  el.textContent = text;
  el.className = "msg " + (kind || "");
}
function show(id) { document.getElementById(id).classList.remove("hidden"); }
function hide(id) { document.getElementById(id).classList.add("hidden"); }
function setLoading(button, loading) {
  if (!button) return;
  button.disabled = loading;
  button.textContent = loading ? "…" : button.dataset.label || button.textContent;
}

// ---------- api ----------
async function api(path, options = {}) {
  const url = apiBase + path;
  const headers = { "Content-Type": "application/json" };
  // Only attach DevActive JWTs to approved origins. Never send
  // authentication tokens to arbitrary hosts. Firebase SDK requests
  // and Firebase App Check traffic do not go through this function.
  if (token && !isApprovedOrigin(apiBase)) {
    const err = new Error("Unapproved API origin");
    err.status = 403;
    throw err;
  }
  if (token) headers.Authorization = "Bearer " + token;
  const init = { ...options, headers: { ...headers, ...(options.headers || {}) } };
  const res = await fetch(url, init);
  const bodyText = await res.text();
  if (!res.ok) {
    const err = new Error(bodyText || `HTTP ${res.status}`);
    err.status = res.status;
    err.body = bodyText;
    throw err;
  }
  if (!bodyText) return null;
  try { return JSON.parse(bodyText); } catch { return bodyText; }
}

// ---------- auth ----------
async function loadSession() {
  token = await getItem(STORAGE.TOKEN, null);
  apiBase = await getItem(STORAGE.API_BASE, DEFAULT_API_BASE);
  el.inputApiBase.value = apiBase;

  const pending = await getItem(STORAGE.PENDING_CODE, null);
  if (pending) {
    el.inputCode.value = pending;
    await removeItem(STORAGE.PENDING_CODE);
  }

  if (token) {
    try {
      const me = await api("/users/me"); // may not exist; tolerate
      // fall through to show analyzer regardless
    } catch (e) {
      // ignore; we show analyzer based on token presence
    }
    showAuthenticated();
    loadHistory();
  } else {
    showUnauthenticated();
  }
}

function showUnauthenticated() {
  hide("panelAnalyzer"); hide("panelSettings");
  show("panelAuth");
  el.userEmail.textContent = "";
}
function showAuthenticated() {
  hide("panelAuth"); hide("panelSettings");
  show("panelAnalyzer");
  el.userEmail.textContent = "Signed in";
}

btn.settings.addEventListener("click", () => {
  const vis = el.panelSettings.classList.contains("hidden") ? "" : "hidden";
  el.panelSettings.classList.toggle("hidden");
  if (!vis) show("panelAuth"); // no-op guard
});

btn.saveApi.addEventListener("click", async () => {
  const v = el.inputApiBase.value.trim();
  if (!v) { setMsg(el.msgApi, "Enter a backend URL", "error"); return; }
  try { new URL(v); } catch { setMsg(el.msgApi, "Invalid URL", "error"); return; }
  apiBase = v;
  await setItem(STORAGE.API_BASE, v);
  setMsg(el.msgApi, "Saved.", "ok");
  if (token) loadHistory();
});
btn.cancelApi.addEventListener("click", () => { el.inputApiBase.value = apiBase; el.panelSettings.classList.add("hidden"); setMsg(el.msgApi, ""); });

btn.login.addEventListener("click", async () => {
  const email = el.inputEmail.value.trim();
  const password = el.inputPassword.value;
  if (!email || !password) { setMsg(el.msgAuth, "Enter email and password", "error"); return; }
  setMsg(el.msgAuth, ""); setLoading(btn.login, true);
  try {
    // OAuth2 password grant (form data), matching existing /auth/login contract.
    const fd = new URLSearchParams();
    fd.set("username", email);
    fd.set("password", password);
    const res = await fetch(apiBase + "/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: fd,
    });
    const bodyText = await res.text();
    if (!res.ok) throw new Error(bodyText || `HTTP ${res.status}`);
    const data = JSON.parse(bodyText);
    token = data.access_token;
    await setItem(STORAGE.TOKEN, token);
    setMsg(el.msgAuth, "Signed in.", "ok");
    showAuthenticated();
    loadHistory();
  } catch (e) {
    setMsg(el.msgAuth, "Sign in failed: " + e.message, "error");
  } finally { setLoading(btn.login, false); }
});

btn.register.addEventListener("click", async () => {
  const email = el.inputEmail.value.trim();
  const username = el.inputUsername.value.trim();
  const password = el.inputPassword.value;
  if (!email || !username || !password) { setMsg(el.msgAuth, "Enter email, username and password", "error"); return; }
  setMsg(el.msgAuth, ""); setLoading(btn.register, true);
  try {
    const data = await api("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, username, password }),
    });
    setMsg(el.msgAuth, "Registered. Check your email to verify before signing in.", "ok");
  } catch (e) {
    setMsg(el.msgAuth, "Register failed: " + e.message, "error");
  } finally { setLoading(btn.register, false); }
});

btn.verify.addEventListener("click", async () => {
  const tok = el.inputVerifyToken.value.trim();
  if (!tok) { setMsg(el.msgAuth, "Enter the verification token", "error"); return; }
  setMsg(el.msgAuth, ""); setLoading(btn.verify, true);
  try {
    await api("/auth/verify", { method: "POST", body: JSON.stringify({ token: tok }) });
    setMsg(el.msgAuth, "Email verified. You can now sign in.", "ok");
  } catch (e) {
    setMsg(el.msgAuth, "Verification failed: " + e.message, "error");
  } finally { setLoading(btn.verify, false); }
});

btn.logout.addEventListener("click", async () => {
  token = null;
  await removeItem(STORAGE.TOKEN);
  showUnauthenticated();
  el.listHistory.innerHTML = "";
  hide("panelHistory"); hide("panelResult");
  setMsg(el.msgAnalyzer, "Signed out.", "ok");
});

// ---------- analyzer ----------
btn.analyze.addEventListener("click", async () => {
  if (!token) { showUnauthenticated(); return; }
  const code = el.inputCode.value.trim();
  const language = el.inputLanguage.value.trim();
  const instruction = el.inputInstruction.value.trim();
  if (!code || !language || !instruction) {
    setMsg(el.msgAnalyzer, "Fill code, language and instruction", "error"); return;
  }
  setMsg(el.msgAnalyzer, ""); setLoading(btn.analyze, true);
  hide("panelResult"); hide("panelHistory");
  try {
    const data = await api("/analyzer/analyze", {
      method: "POST",
      body: JSON.stringify({ code, language, instruction }),
    });
    showResult(data);
    await loadHistory();
  } catch (e) {
    setMsg(el.msgAnalyzer, "Analysis failed: " + e.message, "error");
  } finally { setLoading(btn.analyze, false); }
});

function showResult(data) {
  show("panelResult");
  el.outputResult.textContent = data.analysis_text || "";
  const parts = [];
  if (data.provider) parts.push("Provider: " + data.provider);
  if (data.model_name) parts.push("Model: " + data.model_name);
  if (typeof data.latency_ms === "number") parts.push("Latency: " + data.latency_ms + "ms");
  el.metaResult.textContent = parts.join("  ·  ");
}

btn.assist.addEventListener("click", async () => {
  if (!token) { showUnauthenticated(); return; }
  const code = el.inputCode.value.trim();
  const language = el.inputLanguage.value.trim();
  const analysisText = el.outputResult.textContent.trim();
  const instruction = el.inputAssist.value.trim();
  if (!code || !language || !analysisText || !instruction) {
    setMsg(el.msgAssist, "Fill all fields and run an analysis first", "error"); return;
  }
  setMsg(el.msgAssist, ""); setLoading(btn.assist, true);
  try {
    const data = await api("/analyzer/assist", {
      method: "POST",
      body: JSON.stringify({ code, language, analysis_text: analysisText, instruction }),
    });
    const prev = el.outputResult.textContent;
    el.outputResult.textContent = prev + "\n\n---\nAssistant: " + (data.assistance_text || "");
    setMsg(el.msgAssist, "Assistance received (proposed correction — not applied or verified).", "ok");
  } catch (e) {
    setMsg(el.msgAssist, "Assistance failed: " + e.message, "error");
  } finally { setLoading(btn.assist, false); }
});

btn.clear.addEventListener("click", () => {
  el.inputCode.value = "";
  hide("panelResult"); hide("panelHistory");
  setMsg(el.msgAnalyzer, "");
});

// ---------- history ----------
async function loadHistory() {
  if (!token) return;
  hide("panelResult");
  el.listHistory.innerHTML = "";
  show("panelHistory"); hide("panelResult");
  try {
    const sessions = await api("/analyzer/sessions");
    const arr = Array.isArray(sessions) ? sessions : [];
    if (arr.length === 0) { show("emptyHistory"); return; }
    hide("emptyHistory");
    arr.forEach((s) => {
      const li = document.createElement("li");
      li.className = "history-item";
      const title = document.createElement("div");
      title.className = "title";
      title.textContent = s.title || s.instruction || "Analysis";
      const sub = document.createElement("div");
      sub.className = "sub";
      sub.textContent = (s.engine || "backend") + " · " + new Date(s.created_at).toLocaleString() + " · " + s.language;
      li.appendChild(title); li.appendChild(sub);
      li.addEventListener("click", () => restoreSession(s));
      el.listHistory.appendChild(li);
    });
  } catch (e) {
    setMsg(el.msgAnalyzer, "History load failed: " + e.message, "error");
  }
}

async function restoreSession(s) {
  el.inputCode.value = s.code || "";
  el.inputLanguage.value = s.language || "python";
  el.inputInstruction.value = s.instruction || "";
  el.inputEngine.value = s.engine || "backend";
  if (s.result) showResult({ analysis_text: s.result, provider: s.provider, model_name: s.model_name, latency_ms: s.latency_ms });
  hide("panelHistory"); show("panelResult");
  setMsg(el.msgAnalyzer, "Restored analysis #" + s.id, "ok");
}

// ---------- init ----------
document.addEventListener("DOMContentLoaded", loadSession);
