import { loadModels, setSettingsBusy, turnSettings } from "./models.js";
import { installPreview, previewChannel } from "./page-preview.js";

const host = "com.contextbridge.browser";
const form = document.querySelector("#composer");
const question = document.querySelector("#question");
const transcript = document.querySelector("#transcript");
const status = document.querySelector("#status");
const send = document.querySelector("#send");
const cancel = document.querySelector("#cancel");
const reset = document.querySelector("#reset");
const contextSource = document.querySelector("#context-source");
const contextText = document.querySelector("#context-text");
const panelWindow = chrome.windows.getCurrent().then((window) => window.id);
const modelsReady = loadModels(host);
const tabHint = "Click the ContextBridge toolbar icon on the tab you want to use.";

let port;
let scope;
let reply;
let busy = false;
let generation = 0;
let preview;
let previewVersion = 0;

function renderBusy(active, canCancel = active) {
  busy = active;
  send.disabled = active;
  cancel.hidden = !canCancel;
  cancel.disabled = false;
  setSettingsBusy(active);
}

function newChat(message = "") {
  generation += 1;
  const previous = port;
  port = scope = reply = undefined;
  previous?.disconnect();
  transcript.replaceChildren();
  status.textContent = message;
  renderBusy(false);
}

function appendMessage(role, content, context) {
  const article = document.createElement("article");
  article.dataset.role = role;
  const heading = document.createElement("strong");
  heading.textContent = role;
  const text = document.createElement("p");
  text.textContent = content;
  article.append(heading, text);
  if (context) {
    const source = document.createElement("small");
    source.textContent = context;
    article.append(source);
  }
  transcript.append(article);
  transcript.scrollTop = transcript.scrollHeight;
  return text;
}

// This function executes in the authorized tab's isolated world.
function readPage() {
  if (!["http:", "https:"].includes(location.protocol) || !document.body) return null;
  const selection = window.getSelection()?.toString().trim();
  return {
    source: selection ? "selection" : "page",
    title: document.title.slice(0, 300).toWellFormed(),
    origin: location.origin.slice(0, 2048),
    text: (selection || document.body.innerText.trim()).slice(0, 24000).toWellFormed(),
  };
}

function originOf(url) {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, windowId: await panelWindow });
  return tab;
}

function showContext(source, text) {
  contextSource.textContent = source;
  contextText.textContent = text;
}

function clearPreview(text) {
  previewVersion += 1;
  const previous = preview;
  preview = undefined;
  previous?.disconnect();
  showContext("Page context", text);
}

async function refreshPreview() {
  clearPreview("Checking the current tab…");
  const version = previewVersion;
  try {
    const tab = await activeTab();
    if (tab?.id == null || !/^https?:/.test(tab.url ?? "")) throw new Error(tabHint);
    const [injection] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: installPreview,
      args: [previewChannel],
    });
    if (version !== previewVersion) return;
    const connection = chrome.tabs.connect(tab.id, { name: previewChannel, documentId: injection.documentId });
    preview = connection;
    connection.onMessage.addListener(({ selection, title }) => {
      if (preview !== connection) return;
      if (selection) showContext("Selection", selection);
      else showContext("Page text", title || originOf(tab.url));
    });
    connection.onDisconnect.addListener(() => {
      // Read lastError even if this port is obsolete.
      void chrome.runtime.lastError;
      if (preview === connection) clearPreview(tabHint);
    });
  } catch {
    if (version === previewVersion) showContext("Page context", tabHint);
  }
}

async function capture(tab) {
  if (tab?.id == null) throw new Error(tabHint);
  let result;
  try {
    [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: readPage,
    });
  } catch {
    throw new Error(`This page is unavailable. ${tabHint}`);
  }
  const current = await activeTab();
  if (current?.id !== tab.id || current.url !== tab.url) {
    throw new Error("The active page changed. Send again to use the current page.");
  }
  const page = result?.result;
  if (!page?.text) throw new Error("This page has no readable text. Choose another web page.");
  if (originOf(tab.url) !== page.origin) {
    throw new Error("The active page changed. Send again to use the current page.");
  }
  return { tabId: tab.id, page };
}

function connect() {
  const connection = chrome.runtime.connectNative(host);
  connection.onMessage.addListener((message) => {
    if (port !== connection) return;
    if (message.type === "delta" && reply && !cancel.disabled) {
      reply.append(message.text);
      status.textContent = "Codex is responding…";
      transcript.scrollTop = transcript.scrollHeight;
    } else if (message.type === "done" || message.type === "error") {
      const label = message.status === "interrupted" ? "Cancelled." : "Answer complete.";
      status.textContent = message.message || label;
      if (reply && !reply.textContent) reply.textContent = status.textContent;
      reply = undefined;
      renderBusy(false);
      if (message.type === "error") {
        port = undefined;
        connection.disconnect();
      }
    }
  });
  connection.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    if (port !== connection) return;
    port = undefined;
    status.textContent = error ? `Codex helper: ${error.message}` : "Codex helper disconnected.";
    if (reply && !reply.textContent) reply.textContent = status.textContent;
    reply = undefined;
    renderBusy(false);
  });
  return connection;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const draft = question.value;
  const prompt = draft.trim().toWellFormed();
  if (busy || !prompt) return;
  let attempt = generation;
  renderBusy(true, false);
  status.textContent = "Preparing your question…";
  try {
    const tab = await activeTab();
    await modelsReady;
    if (attempt !== generation) return;
    const settings = turnSettings();
    const { tabId, page } = await capture(tab);
    if (attempt !== generation) return;
    if (scope && (scope.tabId !== tabId || scope.origin !== page.origin || !port)) {
      newChat();
      attempt = generation;
    }
    scope = { tabId, origin: page.origin };
    port ??= connect();
    port.postMessage({ type: "ask", question: prompt, page, ...settings });
    appendMessage("You", prompt, `${page.source === "selection" ? "Selection" : "Page text"} · ${page.title || page.origin}`);
    reply = appendMessage("Codex", "");
    if (question.value === draft) question.value = "";
    renderBusy(true);
    status.textContent = "Waiting for Codex…";
  } catch (error) {
    if (attempt !== generation) return;
    status.textContent = error.message;
    renderBusy(false);
  }
});

question.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.altKey ||
      event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!event.repeat && !busy) form.requestSubmit();
});

cancel.addEventListener("click", () => {
  cancel.disabled = true;
  status.textContent = "Cancelling…";
  try {
    port?.postMessage({ type: "cancel" });
  } catch {
    newChat("Codex helper disconnected.");
  }
});
reset.addEventListener("click", () => {
  newChat();
  question.focus();
});

chrome.tabs.onActivated.addListener(async ({ windowId, tabId }) => {
  if (windowId !== await panelWindow) return;
  if (scope ? tabId !== scope.tabId : busy) newChat();
  void refreshPreview();
});
chrome.tabs.onUpdated.addListener(async (tabId, change, tab) => {
  if ((!change.url && !change.status) || tab.windowId !== await panelWindow) return;
  const url = change.url || tab.url;
  // The new URL may be hidden after activeTab is revoked. Wait for a
  // completed navigation before treating a missing URL as a scope change.
  if (scope?.tabId === tabId && (url || change.status === "complete") &&
      originOf(url) !== scope.origin) newChat();
  if (!tab.active) return;
  if (change.status === "loading") clearPreview("Waiting for the page to load…");
  else void refreshPreview();
});
chrome.runtime.onMessage.addListener((message, sender) => {
  if (message.type !== "page-access" || sender.tab) return;
  void panelWindow.then((id) => {
    if (id === message.windowId) void refreshPreview();
  });
});

void refreshPreview();
