const STORAGE_KEY = "agentChatSession";

const loginCard = document.getElementById("login-card");
const chatCard = document.getElementById("chat-card");
const loginForm = document.getElementById("login-form");
const loginError = document.getElementById("login-error");
const loginBtn = document.getElementById("login-btn");
const authTitle = document.getElementById("auth-title");
const authSubtitle = document.getElementById("auth-subtitle");
const emailWrap = document.getElementById("email-wrap");
const emailInput = document.getElementById("email");
const confirmPasswordWrap = document.getElementById("confirm-password-wrap");
const confirmPasswordInput = document.getElementById("confirm-password");
const authModeNote = document.getElementById("auth-mode-note");
const authToggle = document.getElementById("auth-toggle");

const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const sendBtn = document.getElementById("send-btn");
const chatLog = document.getElementById("chat-log");
const chatError = document.getElementById("chat-error");
const welcomeText = document.getElementById("welcome-text");
const logoutBtn = document.getElementById("logout-btn");

let session = null;
let authMode = "login";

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

function setAuthMode(mode) {
  const isRegister = mode === "register";
  authMode = mode;
  emailWrap.classList.toggle("hidden", !isRegister);
  confirmPasswordWrap.classList.toggle("hidden", !isRegister);
  emailInput.required = isRegister;
  confirmPasswordInput.required = isRegister;

  authTitle.textContent = isRegister ? "Create your account" : "Sign in to chat";
  authSubtitle.textContent = isRegister
    ? "Register with username, email, and password."
    : "Use your username and password to open a secure session.";

  loginBtn.textContent = isRegister ? "Register" : "Login";
  authModeNote.textContent = isRegister ? "Already have an account?" : "Need an account?";
  authToggle.textContent = isRegister ? "Back to login" : "Register";
}

function extractErrorMessage(payload, fallback) {
  if (!payload) {
    return fallback;
  }
  if (typeof payload.detail === "string") {
    return payload.detail;
  }
  return fallback;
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

async function checkSessionToken(token) {
  const response = await fetch("/auth/me", {
    method: "GET",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, "Session is invalid or expired."));
  }

  return payload;
}

async function loginUser(username, password) {
  const response = await fetch("/auth", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ username, password }),
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, "Login failed."));
  }

  return payload;
}

async function registerUser(username, email, password) {
  const response = await fetch("/auth/register", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ username, email, password }),
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, "Registration failed."));
  }

  return payload;
}

async function sendQuestion(question) {
  const response = await fetch("/api/ask", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${session.token}`,
    },
    body: JSON.stringify({ question }),
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    throw new Error(extractErrorMessage(payload, "Request failed."));
  }
  return payload;
}

function loadChatState() {
  chatLog.textContent = "";
  welcomeText.textContent = `Welcome, ${session.username}`;
  addMessage("assistant", `Hi ${session.username}. Ask me anything about your deployment backend.`);
  showView("chat");
  chatInput.focus();
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  loginError.textContent = "";

  const formData = new FormData(loginForm);
  const username = (formData.get("username") || "").toString().trim();
  const email = (formData.get("email") || "").toString().trim();
  const password = (formData.get("password") || "").toString();
  const confirmPassword = (formData.get("confirmPassword") || "").toString();

  if (!username || !password) {
    loginError.textContent = "Username and password are required.";
    return;
  }

  if (authMode === "register" && !email) {
    loginError.textContent = "Email is required for registration.";
    return;
  }

  if (authMode === "register" && password !== confirmPassword) {
    loginError.textContent = "Confirm password does not match.";
    return;
  }

  loginBtn.disabled = true;
  loginBtn.textContent = authMode === "register" ? "Registering..." : "Logging in...";

  try {
    const authResult = authMode === "register"
      ? await registerUser(username, email, password)
      : await loginUser(username, password);

    writeSession({
      username: authResult.username,
      email: authResult.email,
      token: authResult.access_token,
    });
    loadChatState();
  } catch (error) {
    loginError.textContent = error.message;
  } finally {
    loginBtn.disabled = false;
    loginBtn.textContent = authMode === "register" ? "Register" : "Login";
  }
});

authToggle.addEventListener("click", () => {
  setAuthMode(authMode === "register" ? "login" : "register");
  loginError.textContent = "";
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
  setAuthMode("login");
  showView("login");
});

window.addEventListener("DOMContentLoaded", async () => {
  setAuthMode("login");
  session = readSession();
  if (!session?.token || !session?.username) {
    showView("login");
    return;
  }

  try {
    const user = await checkSessionToken(session.token);
    session.username = user.username;
    session.email = user.email;
    writeSession(session);
    loadChatState();
  } catch {
    clearSession();
    setAuthMode("login");
    showView("login");
  }
});