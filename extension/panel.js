import { readProjectAttachment, TEXT_EXTENSIONS, fitsNativeMessage, requireAttachmentSupport } from "./attachment.js";
import { loadModels, resetModels, pendingModels, refreshModelEfforts, setSettingsBusy, turnSettings } from "./models.js";
import { installPreview, previewChannel } from "./page-preview.js";

const host = "com.contextbridge.browser";
const form = document.querySelector("#composer");
const question = document.querySelector("#question");
const transcript = document.querySelector("#transcript");
const status = document.querySelector("#status");
const send = document.querySelector("#send");
const cancel = document.querySelector("#cancel");
const reset = document.querySelector("#reset");
const provider = document.querySelector("#provider");
const contextSource = document.querySelector("#context-source");
const contextText = document.querySelector("#context-text");
const fileInfo = document.querySelector("#attachment-info");
const fileName = document.querySelector("#attachment-name");
const fileRemove = document.querySelector("#attachment-remove");
const projectControls = document.querySelector("#project-controls");
const projectChoose = document.querySelector("#project-choose");
const projectFile = document.querySelector("#project-file");
const projectClear = document.querySelector("#project-clear");
const projectStatus = document.querySelector("#project-status");
const canPickProject = typeof window.showDirectoryPicker === "function" && typeof window.showOpenFilePicker === "function";
const modelSettings = document.querySelector("#model-settings");
const localAccess = document.querySelector("#local-access");
const panelWindow = chrome.windows.getCurrent().then((window) => window.id);
const providerProtocols = {
  claude: { label: "Claude Code", protocol: "claude-ask-v4", consent: "claude-cli-v2", timeout: 12000 },
  agy: { label: "Antigravity", protocol: "agy-ask-acp-v3", consent: "agy-cli-v1", timeout: 45000 },
  copilot: { label: "GitHub Copilot", protocol: "copilot-cli-acp-v2", consent: "copilot-cli-v2", timeout: 45000 },
};
const attachmentProtocol = "utf8-text-v1";
let modelsReady;
const tabHint = "Click the ContextBridge toolbar icon on the tab you want to use.";

let port;
const connectionCapabilities = new WeakMap();
const confirmedProviders = new WeakMap();
let scope;
let reply;
let busy = false;
let generation = 0;
let preview;
let previewVersion = 0;
let attachment;
let attachmentLabel;
let attachmentVersion = 0;
let project;

function clearAttachment() {
  attachmentVersion += 1;
  attachment = undefined;
  attachmentLabel = undefined;
  fileInfo.hidden = true;
  fileName.textContent = "";
}

fileRemove.addEventListener("click", () => {
  clearAttachment();
  status.textContent = "";
  projectFile.focus();
});

function providerLabel(name) {
  return providerProtocols[name]?.label ?? "Codex";
}

function renderProvider() {
  modelSettings.hidden = false;
  localAccess.hidden = provider.value !== "agy";
  send.title = `Share your question, page context, and any selected file with ${providerLabel(provider.value)}`;
}

modelSettings.addEventListener("toggle", () => {
  if (modelSettings.open && !busy && !(scope && provider.value !== "codex")) modelsReady = loadModels(host);
});

document.querySelector("#model").addEventListener("change", () => refreshModelEfforts(host));

function showAttachment(selected, label, size) {
  attachment = selected;
  attachmentLabel = label;
  fileName.textContent = `${label} · ${size} bytes`;
  fileInfo.hidden = false;
  status.textContent = "";
}

function renderProject() {
  projectControls.hidden = !canPickProject;
  projectChoose.textContent = project ? "Change project folder" : "Choose project folder";
  projectFile.hidden = projectClear.hidden = projectStatus.hidden = !project;
  projectStatus.textContent = project ? project.directory.name : "";
}

projectChoose.addEventListener("click", async () => {
  if (busy || !canPickProject) return;
  const attempt = generation;
  const version = attachmentVersion;
  renderBusy(true, false);
  try {
    const [directory, tab] = await Promise.all([window.showDirectoryPicker({ mode: "read" }), activeTab()]);
    if (attempt !== generation || version !== attachmentVersion) return;
    const origin = originOf(tab?.url);
    if (tab?.id == null || !/^https?:/.test(tab.url ?? "")) throw new Error(tabHint);
    project = { directory, tabId: tab.id, origin };
    newChat("Project folder selected. Use @file to add a file to your next message.");
  } catch (error) {
    if (attempt === generation && version === attachmentVersion && error.name !== "AbortError") {
      status.textContent = error.message === tabHint ? tabHint : "The browser could not open that project folder.";
    }
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

projectFile.addEventListener("click", async () => {
  if (busy || !project) return;
  const attempt = generation;
  const version = attachmentVersion;
  const { directory } = project;
  renderBusy(true, false);
  try {
    const [handle] = await window.showOpenFilePicker({ startIn: directory,
      types: [{ description: "Text files", accept: { "text/plain": TEXT_EXTENSIONS } }],
      excludeAcceptAllOption: true });
    if (!handle || attempt !== generation || version !== attachmentVersion) return;
    const selected = await readProjectAttachment(directory, handle);
    if (attempt !== generation || version !== attachmentVersion) return;
    clearAttachment();
    showAttachment(selected.attachment, selected.label, selected.size);
  } catch (error) {
    if (attempt === generation && version === attachmentVersion && error.name !== "AbortError") {
      status.textContent = error instanceof Error ? error.message : "The browser could not read that project file.";
    }
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

projectClear.addEventListener("click", () => {
  project = undefined;
  newChat("Project closed. Start a new chat.");
  projectChoose.focus();
});

function renderBusy(active, canCancel = active) {
  busy = active;
  send.disabled = active;
  cancel.hidden = !canCancel;
  cancel.disabled = false;
  setSettingsBusy(active, Boolean(scope && provider.value !== "codex"));
  document.querySelector("#settings-lock").hidden = !scope || provider.value === "codex";
  provider.disabled = active;
  fileRemove.disabled = active;
  projectChoose.disabled = projectFile.disabled = projectClear.disabled = active;
  renderProject();
}

provider.addEventListener("change", () => {
  project = undefined;
  modelSettings.open = false;
  resetModels(provider.value);
  modelsReady = undefined;
  renderProvider();
  newChat();
});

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

function connect(providerName = "codex") {
  const connection = chrome.runtime.connectNative(host);
  connection.onMessage.addListener((message) => {
    if (port !== connection) return;
    if (message.type === "capabilities" && message.attachment === attachmentProtocol) {
      connectionCapabilities.set(connection, true);
    } else if (message.type === "delta" && reply && !cancel.disabled) {
      reply.append(message.text);
      status.textContent = `${providerLabel(providerName)} is responding…`;
      transcript.scrollTop = transcript.scrollHeight;
    } else if ((message.type === "done" || message.type === "error") && (!busy || reply)) {
      const label = message.status === "interrupted" ? "Cancelled." : "Answer complete.";
      status.textContent = message.message || label;
      if (reply && !reply.textContent) reply.textContent = status.textContent;
      reply = undefined;
      renderBusy(false);
      if (message.type === "error" || (providerName === "claude" && message.status === "interrupted")) {
        port = undefined;
        connection.disconnect();
      }
    }
  });
  connection.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    if (port !== connection) return;
    port = undefined;
    status.textContent = error ? `Helper: ${error.message}` : "Helper disconnected.";
    if (reply && !reply.textContent) reply.textContent = status.textContent;
    const wasResponding = Boolean(reply);
    reply = undefined;
    if (!busy || wasResponding) renderBusy(false);
  });
  return connection;
}

function exchange(connection, request, accept, timeout = 5000) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => finish(reject), timeout);
    function finish(callback, value) {
      clearTimeout(timer);
      connection.onMessage.removeListener(onMessage);
      connection.onDisconnect.removeListener(onDisconnect);
      callback(value);
    }
    function onMessage(message) {
      if (accept(message)) finish(resolve, message);
      else if (message?.type === "error") finish(reject, message.diagnostic);
    }
    function onDisconnect() { finish(reject); }
    connection.onMessage.addListener(onMessage);
    connection.onDisconnect.addListener(onDisconnect);
    try { connection.postMessage(request); } catch { finish(reject); }
  });
}

async function negotiateProvider(connection, name, verifyCurrent, checkConnection, settings) {
  const { label, protocol, consent, timeout } = providerProtocols[name];
  try {
    const selected = await exchange(connection, { type: "select_provider", provider: name },
      message => message?.type === "provider_selected");
    if (selected.provider !== name || selected.protocol !== protocol || selected.consent !== consent ||
        selected.attachment !== attachmentProtocol) {
      throw new Error();
    }

    // The user submitted this Ask. Grant consent only on its negotiated port.
    await verifyCurrent(connection);
    checkConnection(connection);
    const granted = await exchange(connection, { type: "consent", provider: name, grant: true, ...(Object.keys(settings).length ? { settings } : {}) },
      message => message?.type === "consent", timeout);
    if (granted.provider !== name || granted.granted !== true) throw new Error();
  } catch (error) {
    if (error === "version_rejected") throw new Error(`This ${label} CLI version is unsupported by the helper.`);
    if (error?.message) throw error;
    throw new Error(`The ContextBridge helper could not start an Ask chat with ${label}. Check that your CLI is available and the helper is up to date.`);
  }

  await verifyCurrent(connection);
  confirmedProviders.set(connection, name);
  connectionCapabilities.set(connection, true);
}

function negotiateAttachment(connection) {
  return requireAttachmentSupport(() => exchange(connection, { type: "hello" },
    message => message?.type === "capabilities"));
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const draft = question.value;
  const prompt = draft.trim().toWellFormed();
  if (busy || !prompt) return;
  const selectedProvider = Object.hasOwn(providerProtocols, provider.value) ? provider.value : "codex";
  const selectedAttachment = attachment;
  const selectedLabel = attachmentLabel;
  let selectedVersion = attachmentVersion;
  let attempt = generation;
  let newConnection;
  renderBusy(true, false);
  status.textContent = "Preparing your question…";
  try {
    if (selectedProvider === "codex") await (modelsReady ??= loadModels(host));
    await pendingModels();
    if (attempt !== generation) return;
    const tab = await activeTab();
    const pageURL = tab?.url;
    const settings = turnSettings();
    const { tabId, page } = await capture(tab);
    if (attempt !== generation) return;
    if (project && (project.tabId !== tabId || project.origin !== page.origin)) {
      project = undefined;
      newChat("The page changed. Choose the project folder again to use project context.");
      return;
    }
    if (scope && (scope.tabId !== tabId || scope.origin !== page.origin)) {
      if (selectedAttachment) {
        newChat("The page changed. Select the file again and resend.");
        return;
      }
      newChat();
      attempt = generation;
      selectedVersion = attachmentVersion;
      renderBusy(true, false);
    }
    if (scope && !port) {
      // A disconnected helper lost the old conversation, but the page is unchanged.
      newChat("", true);
      attempt = generation;
      renderBusy(true, false);
    }
    const request = { type: "ask", question: prompt, page, ...(selectedProvider === "codex" ? settings : {}),
      ...(selectedAttachment ? { attachment: selectedAttachment } : {}) };
    if (!fitsNativeMessage(request)) throw new Error("The message is too large to send. Reduce the question or page selection.");

    function checkConnection(connection) {
      if (attempt !== generation) throw new Error("The chat changed. Send again.");
      if (selectedVersion !== attachmentVersion) throw new Error("The page or attachment changed. Send again.");
      if (!connection || port !== connection) throw new Error("The helper disconnected. Send again.");
    }

    async function verifyCurrent(connection) {
      const current = await activeTab();
      if (current?.id !== tabId || current.url !== pageURL) throw new Error("The active page changed. Send again.");
      checkConnection(connection);
    }

    if (selectedVersion !== attachmentVersion) throw new Error("The page or attachment changed. Send again.");
    if (!port) {
      newConnection = port = connect(selectedProvider);
      if (selectedProvider !== "codex") {
        await negotiateProvider(newConnection, selectedProvider, verifyCurrent, checkConnection, settings);
      } else if (selectedAttachment) {
        await negotiateAttachment(newConnection);
        await verifyCurrent(newConnection);
      }
    }
    const connection = newConnection ?? port;
    checkConnection(connection);
    if (selectedProvider !== "codex" && confirmedProviders.get(connection) !== selectedProvider) {
      throw new Error(`The helper did not confirm Ask support for ${providerLabel(selectedProvider)}.`);
    }
    if (selectedAttachment && !connectionCapabilities.get(connection)) {
      throw new Error("This chat helper does not confirm attachment support. Start a new chat to attach a file.");
    }
    connection.postMessage(request);
    scope = { tabId, origin: page.origin };
    appendMessage("You", prompt, `${page.source === "selection" ? "Selection" : "Page text"} · ${page.title || page.origin}${selectedAttachment ? ` · File: ${selectedLabel}` : ""}`);
    reply = appendMessage(providerLabel(selectedProvider), "");
    if (question.value === draft) question.value = "";
    clearAttachment();
    renderBusy(true);
    status.textContent = `Waiting for ${providerLabel(selectedProvider)}…`;
  } catch (error) {
    if (attempt !== generation) return;
    if (newConnection && port === newConnection) {
      port = undefined;
      newConnection.disconnect();
    }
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
    newChat("Helper disconnected.");
  }
});
reset.addEventListener("click", () => {
  newChat();
  question.focus();
});

chrome.tabs.onActivated.addListener(async ({ windowId, tabId }) => {
  if (windowId !== await panelWindow) return;
  clearAttachment();
  if (project && tabId !== project.tabId) {
    project = undefined;
    newChat();
  } else if (scope ? tabId !== scope.tabId : busy) newChat();
  void refreshPreview();
});
chrome.tabs.onUpdated.addListener(async (tabId, change, tab) => {
  if ((!change.url && !change.status) || tab.windowId !== await panelWindow) return;
  const url = change.url || tab.url;
  // The new URL may be hidden after activeTab is revoked. Wait for a
  // completed navigation before treating a missing URL as a scope change.
  if (project?.tabId === tabId && (url || change.status === "complete") &&
      originOf(url) !== project.origin) {
    project = undefined;
    newChat();
  } else if (scope?.tabId === tabId && (url || change.status === "complete") &&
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

renderProvider();
renderProject();
void refreshPreview();
