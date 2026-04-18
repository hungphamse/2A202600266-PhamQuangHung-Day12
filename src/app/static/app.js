const STORAGE_KEY = "agentChatSession";

const loginCard = document.getElementById("login-card");
const chatCard = document.getElementById("chat-card");
const loginForm = document.getElementById("login-form");
const loginError = document.getElementById("login-error");
const loginBtn = document.getElementById("login-btn");

const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const chatLog = document.getElementById("chat-log");
const chatError = document.getElementById("chat-error");
const welcomeText = document.getElementById("welcome-text");
const logoutBtn = document.getElementById("logout-btn");

let session = null;

const nowText = () => new Date().toLocaleTimeString();

function showView(view) {
  const isChat = view === "chat";
  loginCard.classList.toggle("visible", !isChat);
  chatCard.classList.toggle("visible", isChat);
}

function readSession() {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) {
    return null;
  }
  try {
    return JSON.parse(raw);
  } catch {
    localStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

function writeSession(nextSession) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(nextSession));
  session = nextSession;
}

function clearSession() {
  localStorage.removeItem(STORAGE_KEY);
  session = null;
}

function addMessage(role, text, timestamp = nowText()) {
  const bubble = document.createElement("article");
  bubble.className = `msg ${role === "user" ? "msg-user" : "msg-assistant"}`;

  const content = document.createElement("p");
  content.textContent = text;
  content.style.margin = "0";

  const meta = document.createElement("small");
  meta.textContent = timestamp;

  bubble.appendChild(content);
  bubble.appendChild(meta);
  chatLog.appendChild(bubble);
  chatLog.scrollTop = chatLog.scrollHeight;
}

async function checkApiKey(apiKey) {
  const response = await fetch("/metrics", {
    method: "GET",
    headers: {
      "X-API-Key": apiKey,
    },
  });

  if (!response.ok) {
    throw new Error("API key is invalid or missing.");
  }
}

async function sendQuestion(question) {
  const response = await fetch("/ask", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-API-Key": session.apiKey,
    },
    body: JSON.stringify({ question }),
  });

  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload?.detail || "Request failed.");
  }
  return payload;
}

function loadChatState() {
  chatLog.textContent = "";
  welcomeText.textContent = `Welcome, ${session.displayName}`;
  addMessage("assistant", `Hi ${session.displayName}. Ask me anything about your deployment backend.`);
  showView("chat");
  chatInput.focus();
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginError.textContent = "";

  const formData = new FormData(loginForm);
  const displayName = (formData.get("displayName") || "").toString().trim();
  const apiKey = (formData.get("apiKey") || "").toString().trim();

  if (!displayName || !apiKey) {
    loginError.textContent = "Display name and API key are required.";
    return;
  }

  loginBtn.disabled = true;
  loginBtn.textContent = "Checking...";

  try {
    await checkApiKey(apiKey);
    writeSession({ displayName, apiKey });
    loadChatState();
  } catch (error) {
    loginError.textContent = error.message;
  } finally {
    loginBtn.disabled = false;
    loginBtn.textContent = "Login";
  }
});

chatForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  chatError.textContent = "";

  const question = chatInput.value.trim();
  if (!question) {
    return;
  }

  addMessage("user", question);
  chatInput.value = "";
  sendBtn.disabled = true;
  sendBtn.textContent = "Sending...";

  try {
    const result = await sendQuestion(question);
    addMessage("assistant", result.answer, new Date(result.timestamp).toLocaleTimeString());
  } catch (error) {
    chatError.textContent = error.message;
  } finally {
    sendBtn.disabled = false;
    sendBtn.textContent = "Send";
    chatInput.focus();
  }
});

logoutBtn.addEventListener("click", () => {
  clearSession();
  chatLog.textContent = "";
  loginForm.reset();
  showView("login");
});

window.addEventListener("DOMContentLoaded", async () => {
  session = readSession();
  if (!session?.apiKey || !session?.displayName) {
    showView("login");
    return;
  }

  try {
    await checkApiKey(session.apiKey);
    loadChatState();
  } catch {
    clearSession();
    showView("login");
  }
});