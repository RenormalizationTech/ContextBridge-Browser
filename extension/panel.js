import { readAttachment, fitsNativeMessage, requireAttachmentSupport } from "./attachment.js";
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
const fileInput = document.querySelector("#attachment");
const fileInfo = document.querySelector("#attachment-info");
const fileName = document.querySelector("#attachment-name");
const fileRemove = document.querySelector("#attachment-remove");
const panelWindow = chrome.windows.getCurrent().then((window) => window.id);
const modelsReady = loadModels(host);
const tabHint = "Click the ContextBridge toolbar icon on the tab you want to use.";

let port;
const connectionCapabilities = new WeakMap();
let scope;
let reply;
let busy = false;
let generation = 0;
let preview;
let previewVersion = 0;
let attachment;
let attachmentVersion = 0;
let attachmentLoading = false;

function clearAttachment() {
  attachmentVersion += 1;
  attachment = undefined;
  attachmentLoading = false;
  fileInput.value = "";
  fileInfo.hidden = true;
  fileName.textContent = "";
}

fileInput.addEventListener("change", () => { void loadAttachmentSelection(); });

async function loadAttachmentSelection() {
  const file = fileInput.files?.[0];
  const version = ++attachmentVersion;
  attachment = undefined;
  fileInfo.hidden = true;
  if (!file) { attachmentLoading = false; return; }
  attachmentLoading = true;
  status.textContent = "Reading attachment…";
  try {
    const result = await readAttachment(file);
    if (version !== attachmentVersion) return;
    attachment = result;
    fileName.textContent = `${result.name} · ${file.size} bytes`;
    fileInfo.hidden = false;
    status.textContent = "";
  } catch (error) {
    if (version !== attachmentVersion) return;
    fileInput.value = "";
    status.textContent = error.message;
  } finally {
    if (version === attachmentVersion) attachmentLoading = false;
  }
}
fileRemove.addEventListener("click", () => { clearAttachment(); status.textContent = ""; fileInput.focus(); });

function renderBusy(active, canCancel = active) {
  busy = active;
  send.disabled = active;
  cancel.hidden = !canCancel;
  cancel.disabled = false;
  setSettingsBusy(active);
  fileInput.disabled = active;
  fileRemove.disabled = active;
}

function newChat(message = "", preserveAttachment = false) {
  generation += 1;
  if (!preserveAttachment) clearAttachment();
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
    if (message.type === "capabilities" && message.attachment === "utf8-text-v1") {
      connectionCapabilities.set(connection, true);
    } else if (message.type === "delta" && reply && !cancel.disabled) {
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
    const wasResponding = Boolean(reply);
    reply = undefined;
    if (!busy || wasResponding) renderBusy(false);
  });
  return connection;
}

function negotiateAttachment(connection) {
  return requireAttachmentSupport(() => new Promise((resolve, reject) => {
    const timeout = setTimeout(() => finish(reject), 5000);
    function finish(callback, value) {
      clearTimeout(timeout);
      connection.onMessage.removeListener(onMessage);
      connection.onDisconnect.removeListener(onDisconnect);
      callback(value);
    }
    function onMessage(message) {
      if (message?.type === "capabilities" || message?.type === "error") finish(resolve, message);
    }
    function onDisconnect() { finish(reject); }
    connection.onMessage.addListener(onMessage);
    connection.onDisconnect.addListener(onDisconnect);
    try { connection.postMessage({ type: "hello" }); }
    catch { finish(reject); }
  }));
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const draft = question.value;
  const prompt = draft.trim().toWellFormed();
  if (busy || !prompt) return;
  if (attachmentLoading) { status.textContent = "Wait for the attachment to finish loading."; return; }
  const selectedAttachment = attachment;
  const selectedVersion = attachmentVersion;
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
    if (scope && (scope.tabId !== tabId || scope.origin !== page.origin)) {
      if (selectedAttachment) {
        newChat("The page changed. Select the file again and resend.");
        return;
      }
      newChat();
      attempt = generation;
    }
    if (scope && !port) {
      // A disconnected helper lost the old conversation, but the page is unchanged.
      newChat("", true);
      attempt = generation;
      renderBusy(true, false);
    }
    let attachmentConnection;
    if (selectedAttachment) {
      if (port) {
        if (!connectionCapabilities.get(port)) {
          throw new Error("This chat helper does not confirm attachment support. Start a new chat to attach a file.");
        }
        attachmentConnection = port;
      } else {
        attachmentConnection = connect();
        port = attachmentConnection;
        try {
          await negotiateAttachment(attachmentConnection);
        } catch (error) {
          if (port === attachmentConnection) {
            port = undefined;
            attachmentConnection.disconnect();
          }
          throw error;
        }
      }
      if (attempt !== generation) return;
      if (selectedVersion !== attachmentVersion) throw new Error("The attachment changed. Select it again and resend.");
      const current = await activeTab();
      if (attempt !== generation) return;
      if (selectedVersion !== attachmentVersion) throw new Error("The attachment changed. Select it again and resend.");
      if (current?.id !== tabId || current.url !== tab.url) throw new Error("The active page changed. Send again.");
      if (port !== attachmentConnection || !connectionCapabilities.get(attachmentConnection)) {
        throw new Error("The attachment helper disconnected. Send again.");
      }
    }
    scope = { tabId, origin: page.origin };
    const request = { type: "ask", question: prompt, page, ...settings,
      ...(selectedAttachment ? { attachment: selectedAttachment } : {}) };
    if (!fitsNativeMessage(request)) throw new Error("The message is too large to send. Reduce the question or page selection.");
    if (!selectedAttachment) port ??= connect();
    port.postMessage(request);
    appendMessage("You", prompt, `${page.source === "selection" ? "Selection" : "Page text"} · ${page.title || page.origin}${selectedAttachment ? ` · File: ${selectedAttachment.name}` : ""}`);
    reply = appendMessage("Codex", "");
    if (question.value === draft) question.value = "";
    clearAttachment();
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
  clearAttachment();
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
  // Navigation can revoke activeTab before the new URL becomes visible.
  if (change.url || change.status === "loading") clearAttachment();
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
