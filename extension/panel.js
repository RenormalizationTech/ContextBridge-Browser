import { TabChats } from "./tab-chats.js";
import { formatReply } from "./reply.js";
import { colabMessage, colabOperation, isColabNotebook, isColabSite } from "./colab.js";
import { readAttachment, readProjectAttachment, TEXT_EXTENSIONS, fitsNativeMessage, requireAttachmentSupport } from "./attachment.js";
import { loadModels, modelSnapshot, restoreModels, resetModels, pendingModels, refreshModelEfforts, setSettingsBusy, turnSettings } from "./models.js";
import { providerError } from "./provider-errors.js";
import { fieldOperation, editRequest, parseEdit } from "./field.js";
import { mailHosts, prepareReply, replyPayload, replyRequest } from "./mail-context.js";
import { formOperation } from "./form-capture.js";
import { buildFormRequest, formMatchPrompt, parseFormMatches } from "./form-plan.js";
import { isOverleafProject, overleafCaptureMessage, overleafEditorOperation, sameOverleafSnapshot } from "./overleaf.js";
import { installPreview, previewChannel } from "./page-preview.js";

const mailContext = document.querySelector("#mail-context");
const replyTarget = document.querySelector("#reply-target");
const replyThread = document.querySelector("#reply-thread");
const replyClear = document.querySelector("#reply-clear");
const replySummary = document.querySelector("#reply-summary");
const replyMessages = document.querySelector("#reply-messages");
const includeSource = document.querySelector("#include-source");
const referencePreview = document.querySelector("#reference-preview");
const fieldCapture = document.querySelector("#field-capture");
const fieldClear = document.querySelector("#field-clear");
const suggestEdit = document.querySelector("#suggest-edit");
const editReview = document.querySelector("#edit-review");
const editTarget = document.querySelector("#edit-target");
const editOriginal = document.querySelector("#edit-original");
const editReplacement = document.querySelector("#edit-replacement");
const editDiscard = document.querySelector("#edit-discard");
const editApply = document.querySelector("#edit-apply");
const editCopy = document.querySelector("#edit-copy");
const siteContext = document.querySelector("#site-context");
const siteAction = document.querySelector("#site-action");
const siteReview = document.querySelector("#site-review");
const siteReviewLabel = document.querySelector("#site-review-label");
const siteSourceLabel = document.querySelector("#site-source-label");
const siteSource = document.querySelector("#site-source");
const siteDiscard = document.querySelector("#site-discard");
const siteApprove = document.querySelector("#site-approve");
const siteResult = document.querySelector("#site-result");
const siteResultLabel = document.querySelector("#site-result-label");
const siteResultText = document.querySelector("#site-result-text");
const siteStop = document.querySelector("#site-stop");
const questionLabel = document.querySelector("#question-label");
const formCapture = document.querySelector("#form-capture");
const formWorkflow = document.querySelector("#form-workflow");
const formFacts = document.querySelector("#form-facts");
const formPreview = document.querySelector("#form-preview");
const formMatch = document.querySelector("#form-match");
const formReview = document.querySelector("#form-review");
const formDestination = document.querySelector("#form-destination");
const formRows = document.querySelector("#form-rows");
const formDiscard = document.querySelector("#form-discard");
const formApply = document.querySelector("#form-apply");

const host = "com.contextbridge.browser";
const form = document.querySelector("#composer");
const question = document.querySelector("#question");
const transcript = document.querySelector("#transcript");
const status = document.querySelector("#status");
const send = document.querySelector("#send");
const cancel = document.querySelector("#cancel");
const reset = document.querySelector("#reset");
const provider = document.querySelector("#provider");
let preferredProvider = provider.value;
const maxExchanges = 20;
const contextSource = document.querySelector("#context-source");
const contextText = document.querySelector("#context-text");
const contextExpand = document.querySelector("#context-expand");
const accessMode = document.querySelector("#site-access-mode");
const accessStatus = document.querySelector("#site-access-status");
const rememberSite = document.querySelector("#remember-site");
const allowAllSites = document.querySelector("#allow-all-sites");
const siteGrants = document.querySelector("#site-grants");
const fileControls = document.querySelector("#file-controls");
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
const excludedPageFields = 'input,textarea,select,[contenteditable]:not([contenteditable="false"]),[data-private],[data-sensitive]';
const tabHint = "Click the ContextBridge toolbar icon on the tab you want to use.";
const restrictedPage = "ContextBridge can’t access this page.";
const allWebsites = ["http://*/*", "https://*/*"];

let port;
let editConnection;
const connectionCapabilities = new WeakMap();
const sharedSource = new WeakMap();

function canIncludeSource(target) {
  return target?.overleaf && !target.siteContext && target.overleaf.length <= 120000 &&
    target.text.length > 0 && target.text.length <= 24000 && target.text.length < target.overleaf.length &&
    target.overleaf.anchor !== target.overleaf.head;
}

function largeSource(target) {
  return Boolean(target?.overleaf && !target.siteContext && (target.reference ? target.overleaf.length : target.text.length) > 24000);
}

function reuseSource(target) {
  return (largeSource(target) || target?.reference) && port && sharedSource.get(target) === port;
}
const confirmedProviders = new WeakMap();
let scope;
let reply;
let busy = false;
let generation = 0;
let preview;
let previewVersion = 0;
let pageTab;
let rememberPattern;
let grantedOrigins;
let changingAccess = false;
let attachment;
let attachmentLabel;
let attachmentVersion = 0;
let project;
let fieldOnly = false;
let field;
let editTurn;
let proposal;
let formPrepared;
let formProposal;
let applying = false;
let siteApproval;
let siteObservation;
let activeId;
let containsRichDraft = false;
const sessionNote = document.querySelector("#session-note");
const chats = new TabChats(connection => {
  if (port !== connection) return;
  port = undefined;
  updateSessionNote();
  renderFieldControls();
});

function updateSessionNote() {
  sessionNote.hidden = !scope || Boolean(port && !scope.trimmed);
  sessionNote.textContent = sessionNote.hidden ? "" : port ?
    "Earlier messages are hidden. The agent may still remember them." :
    "Session closed. Your next question starts a fresh chat.";
}

const siteProfiles = {
  colab: {
    contextAction: "output", captureLabel: "Capture cell output", title: "Colab cell output",
    review: "Review cell run", approve: "Run once", source: "Full cell source",
    describe: target => `Run this exact cell on ${target.page.origin}? Colab will execute it in the notebook runtime.`,
    waiting: "Waiting for Colab to start this cell…", running: "Colab is running this cell…",
    settling: "The cell finished. Waiting for its output…",
    results: {error: "The cell finished with error output.", empty: "The cell finished without text output.", text: "The cell finished."},
    timeout: "Timed out watching the cell. Colab did not expose a confirmed completion. Check the notebook.",
    stopped: "Stopped watching. Check Colab to see whether the cell is still running.",
    stale: "colab_stale", message: colabMessage,
  },
  overleaf: {
    contextAction: "diagnostics", captureLabel: "Capture diagnostics", title: "Overleaf compiler diagnostics",
    review: "Review recompile", approve: "Recompile once", source: "Full active file",
    describe: target => `Recompile the Overleaf project on ${target.page.origin}? The active file is ${target.label}. Overleaf compiles the project using its current settings.`,
    waiting: "Waiting for Overleaf to start compiling…", running: "Overleaf is compiling the project…",
    results: {error: "The compile reported new errors.", diagnostics: "The compile finished with new diagnostics.",
      pdf_unverified: "Overleaf produced a PDF. Compile status is unverified."},
    settling: "Overleaf finished. Waiting for compiler diagnostics…",
    timeout: "Timed out watching the compile. Check Overleaf for its current state.",
    stopped: "Stopped watching. Check Overleaf to see whether the compile is still running.",
    stale: "stale", message: overleafCaptureMessage,
  },
};

function siteProfile(target) {
  return target?.colab ? siteProfiles.colab : target?.overleaf ? siteProfiles.overleaf : undefined;
}

function canSuggest(target) {
  return target && !target.pageSelection && !target.formCapture && !target.siteContext &&
    (!target.colab || target.colabEdit) && (!target.overleaf || target.overleafEdit);
}

function renderReply() {
  const preview = field?.replyPreview;
  mailContext.hidden = !field?.mailSite || Boolean(proposal) || Boolean(field?.replySent);
  replyTarget.hidden = replyThread.hidden = Boolean(preview);
  replyClear.hidden = !preview;
  replyTarget.disabled = replyThread.disabled = replyClear.disabled = busy;
  replyMessages.replaceChildren();
  if (!preview) {
    replySummary.textContent = "Optional. Preview the message you’re answering or the expanded conversation.";
    return;
  }
  const { included, omitted } = preview;
  const count = replyPayload(field.text, included).length;
  const skipped = omitted ? " " + omitted + " omitted for length." : "";
  const retention = ["agy", "copilot"].includes(provider.value)
    ? " Local session retention is unverified for this provider."
    : " Provider history settings may retain them.";
  replySummary.textContent = included.length + " included · " + count + " / 24,000 characters." + skipped +
    " Draft reply shares the draft and listed messages once with " + providerLabel(provider.value) +
    "." + retention;
  for (const message of included) {
    const row = document.createElement("article");
    const details = document.createElement("details");
    details.open = message.replyTarget || included.length === 1;
    const summary = document.createElement("summary");
    summary.textContent = (message.sender || "Message") + (message.replyTarget ? " · Reply target" : "");
    const body = document.createElement("p");
    body.textContent = message.text;
    details.append(summary, body);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Remove";
    remove.setAttribute("aria-label", "Remove message from " + (message.sender || "conversation"));
    remove.disabled = busy;
    remove.addEventListener("click", () => {
      if (busy || field?.replyPreview !== preview) return;
      if (included.length === 1) return changeReply("clearReply");
      preview.included = included.filter(item => item !== message);
      renderReply();
    });
    row.append(details, remove);
    replyMessages.append(row);
  }
}

async function changeReply(action) {
  const target = field;
  if (busy || !target?.mailSite || proposal || target.replySent) return;
  if (attachment) {
    status.textContent = "Remove the attachment before including a conversation.";
    return;
  }
  const attempt = generation;
  renderBusy(true, false);
  status.textContent = "";
  try {
    await verifyField(target);
    const { result, documentId } = await fieldScript(action, target);
    if (attempt !== generation || field !== target) return;
    if (documentId !== target.documentId || !result) throw new Error("The conversation changed. Capture it again.");
    if (result.error) {
      await verifyField(target);
      if (field === target) status.textContent = result.error + " You can also select message text manually.";
      return;
    }
    await verifyField(target);
    if (attempt !== generation || field !== target) return;
    try {
      target.replyPreview = action === "clearReply" ? undefined : prepareReply(target.text, result);
    } catch (error) {
      const cleared = await fieldScript("clearReply", target);
      if (!cleared.result?.ok) throw new Error("The conversation changed. Capture it again.");
      if (field === target) status.textContent = error.message;
      return;
    }
    setContextCollapsed(false);
  } catch (error) {
    if (attempt !== generation) return;
    clearField();
    status.textContent = error.message;
  } finally {
    if (attempt === generation) renderBusy(false);
  }
}

replyTarget.addEventListener("click", () => changeReply("replyTarget"));
replyThread.addEventListener("click", () => changeReply("replyThread"));
replyClear.addEventListener("click", () => changeReply("clearReply"));

function renderFieldControls() {
  renderReply();
  fieldCapture.disabled = fieldClear.disabled = formCapture.disabled = busy;
  reset.disabled = applying;
  const site = siteProfile(field);
  siteContext.hidden = !site;
  siteAction.hidden = !(field?.colabEdit || field?.overleafEdit);
  if (site) {
    siteContext.textContent = site.captureLabel;
    siteAction.textContent = site.review;
  }
  siteContext.disabled = siteAction.disabled = busy || Boolean(siteApproval) || Boolean(proposal);
  siteStop.hidden = !siteObservation;
  siteReview.hidden = !siteApproval;
  fieldClear.hidden = !fieldOnly;
  const batch = Boolean(field?.formCapture);
  send.disabled = busy || batch || (fieldOnly && !field) || Boolean(proposal) || Boolean(siteApproval);
  suggestEdit.hidden = !canSuggest(field) || Boolean(proposal) || Boolean(siteApproval);
  suggestEdit.disabled = send.disabled;
  suggestEdit.title = `Send the previewed text and request a replacement from ${providerLabel(provider.value)}`;
  contextExpand.hidden = !field || batch || Boolean(proposal) || Boolean(siteApproval);
  formWorkflow.hidden = !batch;
  formFacts.disabled = formPreview.disabled = busy || Boolean(formProposal);
  formMatch.hidden = !formPrepared || Boolean(formProposal);
  formMatch.disabled = busy;
  formReview.hidden = !formProposal;
  formApply.disabled = formDiscard.disabled = busy;
  for (const {include, answer} of formProposal?.rows ?? []) include.disabled = answer.disabled = busy;
  questionLabel.hidden = question.hidden = send.hidden = batch;
  question.required = !batch;
  const shortcuts = document.querySelector("#shortcuts");
  const editingDraft = Boolean(field?.rich);
  shortcuts.hidden = batch || Boolean(proposal) || Boolean(siteApproval);
  shortcuts.textContent = editingDraft ? "Enter to suggest an edit · Shift+Enter for a new line" : "Enter to send · Shift+Enter for a new line";
  const keys = "Enter Meta+Enter Control+Enter";
  send.ariaKeyShortcuts = editingDraft ? null : keys;
  suggestEdit.ariaKeyShortcuts = editingDraft ? keys : null;
  const eligible = canIncludeSource(field) && !proposal && !siteApproval;
  document.querySelector("#reference-option").hidden = !eligible;
  includeSource.disabled = busy || !eligible;
  includeSource.checked = Boolean(field?.reference);
  if (eligible) document.querySelector("#reference-label").textContent =
    `Include full file as context (${field.overleaf.length.toLocaleString("en-US")} characters)`;
  referencePreview.hidden = !includeSource.checked;
  if (!includeSource.checked) {
    referencePreview.open = false;
    document.querySelector("#reference-text").textContent = "";
  }
  const large = largeSource(field);
  const reuse = reuseSource(field);
  const notice = document.querySelector("#source-notice");
  notice.hidden = !large && !field?.reference;
  notice.textContent = field?.reference ?
    (reuse ? "Ask uses the shared file. Suggest edit sends it again." :
      "Sends the full file including comments. Only the selection can be replaced." + (large ? " May use more tokens." : "")) :
    reuse ? "Using the source already shared in this chat. Capture again to resend." :
    "Large source may increase token usage and response time.";
  send.dataset.large = String(large && !reuse);
  send.textContent = editingDraft ? "Send to chat" : large && !reuse ? "Send large source" : "Send";
  question.placeholder = editingDraft ? "How should the draft change?" : "What would you like to know?";
  fileControls.hidden = batch || Boolean(proposal) || Boolean(siteApproval);
  questionLabel.textContent = editingDraft ? "Describe an edit or ask a question" :
    canSuggest(field) ? "Ask about this field or describe an edit" : fieldOnly ? "Ask about this context" : "Ask about this page";
  suggestEdit.textContent = field?.replyPreview ? "Draft reply" : "Suggest edit";
  if (field?.replyPreview) {
    send.hidden = send.disabled = fileControls.hidden = true;
    questionLabel.textContent = "Reply instructions";
    question.placeholder = "Agree and suggest 3 pm";
    shortcuts.textContent = "Enter to draft a reply · Shift+Enter for a new line";
    suggestEdit.title = "Share the previewed messages and draft with " + providerLabel(provider.value);
  }
  question.title = shortcuts.hidden ? "" : shortcuts.textContent;
  send.title = `Share your question, current context, and any attached file with ${providerLabel(provider.value)}`;
}

async function fieldScript(action, target, replacement) {
  const [result] = await chrome.scripting.executeScript({
    target: { tabId: target.tabId, ...(target.documentId ? { documentIds: [target.documentId] } : {}) },
    func: fieldOperation,
    args: [action, target.token, target.url, replacement ?? null, excludedPageFields],
  });
  return result;
}

async function formScript(action, target, approvals = null) {
  const [result] = await chrome.scripting.executeScript({
    target: {tabId: target.tabId, ...(target.documentId ? {documentIds: [target.documentId]} : {})},
    func: formOperation,
    args: [action, target.token, target.url, approvals],
  });
  return result;
}

async function overleafScript(target, action = "read", replacement) {
  if (!isOverleafProject(target.url) ||
      (!["read", "reference", "diagnostics"].includes(action) && !target.overleafEdit) ||
      (!["read", "capture"].includes(action) && !target.documentId)) {
    throw new Error("This Overleaf editor is unavailable.");
  }
  const [result] = await chrome.scripting.executeScript({
    target: { tabId: target.tabId, ...(target.documentId ? { documentIds: [target.documentId] } : {}) },
    world: "MAIN",
    func: overleafEditorOperation,
    args: action === "read" ? [target.url] :
      [target.url, action, target.overleafEdit ? target.token : null, replacement ?? null],
  });
  return result;
}

async function colabScript(target, action, replacement) {
  if (!isColabNotebook(target.url) ||
      (!["capture", "captureEdit"].includes(action) && !target.documentId) ||
      (["captureEdit", "apply", "prepareRun", "run", "runStatus"].includes(action) && !target.colabEdit)) {
    throw new Error(colabMessage("colab_scope"));
  }
  try {
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: target.tabId, ...(target.documentId ? { documentIds: [target.documentId] } : {}) },
      world: "MAIN",
      func: colabOperation,
      args: action === "apply" ? [target.url, action, target.token, replacement] : [target.url, action, target.token],
    });
    return result;
  } catch {
    throw new Error(colabMessage("colab_access"));
  }
}

function releaseField(target) {
  if (target.formCapture) return formScript("release", target);
  if (target.colab) return colabScript(target, "release");
  if (target.overleafEdit) return overleafScript(target, "release");
  if (!target.overleaf) return fieldScript("release", target);
  return Promise.resolve();
}

function clearProposal() {
  proposal = undefined;
  formProposal = undefined;
  formReview.hidden = true;
  formDestination.textContent = "";
  formRows.replaceChildren();
  editReview.hidden = true;
  editTarget.textContent = editOriginal.textContent = editReplacement.textContent = "";
}

function clearSiteAction() {
  siteApproval = siteObservation = undefined;
  siteReviewLabel.textContent = siteSource.textContent = "";
  siteReview.hidden = siteResult.hidden = true;
  siteResultLabel.textContent = siteResultText.textContent = "";
}

function clearField() {
  clearSiteAction();
  const previous = field;
  field = undefined;
  formPrepared = undefined;
  formFacts.value = "";
  if (previous) void releaseField(previous).catch(() => {});
  clearProposal();
  if (fieldOnly) showContext("Field context", "Capture a supported field to continue.");
}

async function verifyField(target) {
  const current = await activeTab();
  if (target !== field || current?.id !== target.tabId || current.url !== target.url) {
    throw new Error("The field or page changed. Capture it again.");
  }
  let valid = false;
  try {
    if (target.formCapture) {
      const {documentId, result} = await formScript("verify", target);
      const tab = await activeTab();
      valid = documentId === target.documentId && result?.ok &&
        tab?.id === target.tabId && tab.url === target.url;
    } else if (target.colab) {
      const { documentId, result } = await colabScript(target, "verify");
      const tab = await activeTab();
      valid = documentId === target.documentId && tab?.id === target.tabId && tab.url === target.url &&
        result && !result.issue && result.version === target.colabSnapshot.version &&
        result.anchor === target.colabSnapshot.anchor && result.head === target.colabSnapshot.head &&
        result.text === target.colabSnapshot.text;
    } else if (target.overleaf) {
      const action = target.overleafEdit ? "verify" : target.reference ? "reference" : "read";
      const { documentId, result } = await overleafScript(target, action);
      valid = documentId === target.documentId &&
        (target.overleafEdit ? result?.ok === true : sameOverleafSnapshot(target.overleaf, result));
      if (valid && action === "reference") {
        valid = result.before === target.reference.before && result.after === target.reference.after;
      }
      const tab = await activeTab();
      valid &&= tab?.id === target.tabId && tab.url === target.url;
    } else {
      const { documentId, result } = await fieldScript("verify", target);
      valid = documentId === target.documentId && result?.ok === true;
    }
    if (valid && target.siteContext) {
      const result = await boundSiteResult(target, siteProfile(target).contextAction);
      valid = result.state === target.siteContext.state && result.text === target.siteContext.text;
    }
  } catch {}
  if (!valid || target !== field) throw new Error("The field or page changed. Capture it again.");
}

async function boundSiteResult(target, action) {
  const site = siteProfile(target);
  const tab = await activeTab();
  if (target !== field || tab?.id !== target.tabId || tab.url !== target.url) {
    throw new Error(site.message(site.stale));
  }
  let injection;
  try {
    injection = target.colab ? await colabScript(target, action) : await overleafScript(target, action);
  } catch {
    throw new Error(site.message(site.stale));
  }
  if (target !== field || injection?.documentId !== target.documentId || !injection.result) {
    throw new Error(site.message(site.stale));
  }
  const { result } = injection;
  if (action === "diagnostics" && !result.issue) {
    if (!sameOverleafSnapshot(target.overleaf, result) || !result.diagnostics) {
      throw new Error(site.message(site.stale));
    }
    return result.diagnostics;
  }
  return result;
}

includeSource.addEventListener("change", async () => {
  const target = field;
  if (busy || !canIncludeSource(target) || proposal || siteApproval) return;
  sharedSource.delete(target);
  if (!includeSource.checked) {
    delete target.reference;
    renderFieldControls();
    return;
  }
  const attempt = generation;
  renderBusy(true, false);
  try {
    const result = await boundSiteResult(target, "reference");
    if (attempt !== generation) return;
    if (!sameOverleafSnapshot(target.overleaf, result) ||
        typeof result.before !== "string" || typeof result.after !== "string" ||
        result.before.length !== Math.min(result.anchor, result.head) ||
        result.before.length + result.text.length + result.after.length !== result.length) {
      throw new Error(overleafCaptureMessage("stale"));
    }
    target.reference = { before: result.before, after: result.after };
    document.querySelector("#reference-text").textContent = result.before + result.text + result.after;
  } catch (error) {
    if (attempt === generation) {
      clearField();
      status.textContent = error.message;
    }
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

siteContext.addEventListener("click", async () => {
  const target = field;
  const site = siteProfile(target);
  if (busy || !site || proposal || siteApproval) return;
  const attempt = generation;
  renderBusy(true, false);
  try {
    const result = await boundSiteResult(target, site.contextAction);
    if (attempt !== generation) return;
    if (result.issue) throw new Error(site.message(result.issue));
    delete target.reference;
    target.siteContext = result;
    target.page = { ...target.page, title: site.title, text: result.text };
    showContext(site.title, result.text);
    if (result.state === "empty") status.textContent = "No text was available in the selected context.";
    else status.textContent = "Review the captured text before sending.";
    if (!result.text) contextText.dataset.emptyField = "";
  } catch (error) {
    if (attempt === generation) {
      clearField();
      showContext(site.title, error.message);
    }
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

siteAction.addEventListener("click", async () => {
  const target = field;
  if (busy || !(target?.colabEdit || target?.overleafEdit) || proposal || siteApproval) return;
  const site = siteProfile(target);
  const attempt = generation;
  renderBusy(true, false);
  try {
    const prepared = await boundSiteResult(target, "prepareRun");
    if (attempt !== generation) return;
    if (prepared.issue) throw new Error(site.message(prepared.issue));
    siteApproval = { target };
    setContextCollapsed(true);
    siteReviewLabel.textContent = site.describe(target);
    siteSourceLabel.textContent = site.source;
    siteApprove.textContent = site.approve;
    siteSource.textContent = prepared.text;
  } catch (error) {
    if (attempt === generation) status.textContent = error.message;
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

siteDiscard.addEventListener("click", () => {
  if (!siteApproval || busy) return;
  clearField();
  renderFieldControls();
  status.textContent = "Action approval discarded.";
});

siteStop.addEventListener("click", () => {
  if (!siteObservation) return;
  const { site } = siteObservation;
  clearField();
  renderBusy(false);
  status.textContent = site.stopped;
});

siteApprove.addEventListener("click", async () => {
  const approved = siteApproval;
  if (!approved || busy || approved.target !== field) return;
  const { target } = approved;
  const attempt = generation;
  siteApproval = undefined;
  siteSource.textContent = "";
  const site = siteProfile(target);
  const observation = siteObservation = { site };
  renderBusy(true, false);
  siteResult.hidden = false;
  siteResultLabel.textContent = site.waiting;
  const deadline = Date.now() + 60000;
  let label;
  let text = "";
  try {
    let result = await boundSiteResult(target, "run");
    while (siteObservation === observation && !result.completed && !result.issue) {
      if (Date.now() >= deadline) break;
      if (result.state === "running") siteResultLabel.textContent = site.running;
      if (result.state === "settling" && site.settling) siteResultLabel.textContent = site.settling;
      await new Promise(resolve => setTimeout(resolve, 250));
      if (siteObservation !== observation) return;
      result = await boundSiteResult(target, "runStatus");
    }
    const count = result.errorCount;
    const overleaf = site === siteProfiles.overleaf;
    const countedError = overleaf && Number.isSafeInteger(count) && count > 0 &&
      (result.state === "error" || result.state === "settling");
    if (result.issue) label = (result.completed && result.issue.startsWith("colab_output_") ? "The cell finished. " : "") +
      site.message(result.issue);
    else if (countedError) {
      label = `Overleaf reported ${count} compile ${count === 1 ? "error" : "errors"}.`;
      text = result.text ?? "";
    } else if (!result.completed) {
      if (overleaf && result.pdfProduced) label = site.results.pdf_unverified;
      else label = result.pendingIssue ? ("The cell finished. " + site.message(result.pendingIssue)) : site.timeout;
    } else {
      label = site.results[result.state];
      text = result.text;
    }
  } catch (error) {
    label = error.message;
  } finally {
    if (attempt === generation && siteObservation === observation) {
      clearField();
      renderBusy(false);
      siteResult.hidden = false;
      siteResultLabel.textContent = label;
      siteResultText.textContent = text;
    }
  }
});

fieldCapture.addEventListener("click", async () => {
  if (busy) return;
  fieldOnly = true;
  resetTurnContext(true);
  status.textContent = "";
  const attempt = generation;
  renderBusy(true, false);
  let captured;
  try {
    const tab = await activeTab();
    if (tab?.id == null || !/^https?:/.test(tab.url ?? "")) throw new Error(tabHint);
    const colab = isColabSite(tab.url);
    if (colab && !isColabNotebook(tab.url)) throw new Error(colabMessage("colab_scope"));
    const overleaf = isOverleafProject(tab.url);
    const target = { tabId: tab.id, url: tab.url, token: crypto.randomUUID(),
      overleaf, overleafEdit: overleaf, colab, colabEdit: colab };
    let injection;
    if (overleaf) {
      try {
        injection = await overleafScript(target, "capture");
        if (["read_only", "edit_mode", "edit_limit"].includes(injection?.result?.issue)) {
          target.overleafEdit = false;
          target.documentId = injection.documentId;
          injection = await overleafScript(target, "read");
        }
      } catch {
        throw new Error(`Could not access this Overleaf project. ${tabHint}`);
      }
    } else if (colab) {
      injection = await colabScript(target, "captureEdit");
      if (["colab_notebook", "colab_editor_binding", "colab_edit_limit", "colab_normalization"].includes(injection?.result?.issue)) {
        target.colabEdit = false;
        target.documentId = injection.documentId;
        injection = await colabScript(target, "capture");
      }
    } else {
      injection = await fieldScript("capture", target);
    }
    const { documentId, result } = injection ?? {};
    if (documentId && (!overleaf || target.overleafEdit)) captured = { ...target, documentId };
    if (attempt !== generation) return;
    if (colab && (!documentId || !result || result.issue)) throw new Error(colabMessage(result?.issue));
    if (!documentId || !result) throw new Error(tabHint);
    if (target.documentId && target.documentId !== documentId) throw new Error(tabHint);
    if (overleaf && result.issue) throw new Error(overleafCaptureMessage(result.issue));
    if (!overleaf && result.error) throw new Error(result.error);
    const current = await activeTab();
    if (attempt !== generation) return;
    if (current?.id !== target.tabId || current.url !== target.url) throw new Error(tabHint);
    const title = colab ? (result.anchor !== result.head ? "Colab code selection" : "Colab code cell") :
      overleaf ? (result.anchor !== result.head ? "Overleaf TeX selection" : "Overleaf TeX file") :
      result.kind + (result.selected ? " selection" : "");
    const label = colab ? "" : overleaf ? result.name : result.label;
    const page = { source: result.pageSelection ? "selection" : "field", title, origin: originOf(tab.url), text: result.text };
    field = colab ? { ...captured, colabSnapshot: result, text: result.text, multiline: true, page } :
      overleaf ? { ...target, documentId, overleaf: result, label, text: result.text, multiline: true, page } :
      { ...captured, ...result, page };
    const source = label ? `${label} · ${title}` : title;
    showContext(overleaf ? `${source} · ${result.text.length.toLocaleString("en-US")} characters` : source, result.text);
    if (!result.text) contextText.dataset.emptyField = "";
    if (scope && (field.rich || scope.rich)) disconnectChat();
  } catch (error) {
    if (attempt === generation) showContext("Field context", error.message);
  } finally {
    if (captured && field?.token !== captured.token) void releaseField(captured).catch(() => {});
    if (attempt === generation) renderBusy(false);
  }
});

fieldClear.addEventListener("click", () => {
  if (busy) return;
  fieldOnly = false;
  resetTurnContext(true);
  if (scope?.rich) disconnectChat();
  status.textContent = "";
  renderFieldControls();
  void refreshPreview();
});

formCapture.addEventListener("click", async () => {
  if (busy) return;
  fieldOnly = true;
  resetTurnContext();
  status.textContent = "";
  const attempt = generation;
  renderBusy(true, false);
  let target;
  try {
    const tab = await activeTab();
    if (attempt !== generation) return;
    if (tab?.id == null || !/^https?:/.test(tab.url ?? "") || isColabSite(tab.url) || isOverleafProject(tab.url)) {
      throw new Error("Form capture is unavailable on this page.");
    }
    const pending = {tabId: tab.id, url: tab.url, token: crypto.randomUUID()};
    const {documentId, result} = await formScript("capture", pending).catch(() => {
      throw new Error(tabHint);
    }) ?? {};
    if (documentId && result?.fields) target = {...pending, documentId, formCapture: result.fields};
    if (attempt !== generation) return;
    if (!target) throw new Error(result?.error || tabHint);
    const current = await activeTab();
    if (attempt !== generation) return;
    if (current?.id !== target.tabId || current.url !== target.url) throw new Error("The page changed. Capture the form again.");
    field = {...target, page: {source: "field", title: "Form questions and supplied facts", origin: originOf(current.url)}};
    showContext("Form on " + field.page.origin, field.formCapture.map(item => item.question).join("\n"));
    status.textContent = "Only supported questions are listed. Enter the facts you want to share, then preview the request.";
  } catch (error) {
    if (attempt === generation) showContext("Form context", error.message);
  } finally {
    if (target && field?.token !== target.token) void releaseField(target).catch(() => {});
    if (attempt === generation) renderBusy(false);
  }
});

function clearFormPreview() {
  formPrepared = undefined;
  showContext("Form on " + field.page.origin, field.formCapture.map(item => item.question).join("\n"));
}

formFacts.addEventListener("input", () => {
  if (!field?.formCapture || busy || formProposal) return;
  clearFormPreview();
  status.textContent = "Preview the questions and facts before sending.";
  renderFieldControls();
});

formPreview.addEventListener("click", () => {
  if (!field?.formCapture || busy || formProposal) return;
  clearFormPreview();
  try {
    formPrepared = buildFormRequest(field.formCapture, formFacts.value);
    formPrepared.draft = formFacts.value;
    showContext("Exact request context for " + providerLabel(provider.value), formPrepared.text);
    status.textContent = "Review the questions and facts, then send them for matching.";
  } catch (error) {
    status.textContent = error.message;
  }
  renderFieldControls();
});

function renderFormReview(target, matches, providerName) {
  formDestination.textContent = `Apply the selected answers suggested by ${providerLabel(providerName)} to the form on ${target.page.origin}. The site can receive the values immediately.`;
  const rows = matches.map(({field: item, value, fact, missing}) => {
    const row = document.createElement("fieldset");
    row.className = "form-answer";
    const legend = document.createElement("legend");
    legend.textContent = item.question + (item.required ? " (required)" : "");
    const include = document.createElement("input");
    include.type = "checkbox";
    include.checked = !missing;
    const includeLabel = document.createElement("label");
    includeLabel.append(include, " Apply this answer");
    const answer = document.createElement(item.options ? "select" : item.kind === "textarea" ? "textarea" : "input");
    answer.setAttribute("aria-label", item.question);
    if (item.options) {
      for (const option of [{id: "", label: "Choose an answer"}, ...item.options]) {
        const choice = document.createElement("option");
        choice.value = option.id;
        choice.textContent = option.label;
        answer.append(choice);
      }
    } else if (item.kind !== "textarea") answer.type = item.kind;
    answer.value = value;
    const source = document.createElement("p");
    source.className = "note form-answer-detail";
    const attribution = fact ? `${fact.label}: ${JSON.stringify(fact.value)}` : "";
    source.textContent = missing ? "Missing a matching supplied fact." +
      (attribution ? " No displayed choice uniquely matches " + attribution + "." : "") :
      "Supplied fact — " + attribution;
    if (answer.value !== value) {
      // Some panel controls sanitize proposed text. Keep it visible in the
      // source, but require a deliberate correction before approving it.
      include.checked = false;
      source.textContent += " Enter a value compatible with this field.";
    }
    const issue = document.createElement("p");
    issue.className = "note form-answer-issue";
    issue.setAttribute("role", "status");
    const omitted = () => {
      issue.textContent = !include.checked && item.needsValue ? "This required question will remain unanswered or invalid." : "";
    };
    include.addEventListener("change", omitted);
    answer.addEventListener("input", () => {
      source.textContent = "Source — edited in the panel.";
      omitted();
    });
    omitted();
    row.append(legend, includeLabel, answer, source, issue);
    formRows.append(row);
    return {item, include, answer, issue, omitted};
  });
  formProposal = {target, rows, provider: providerName};
}

formDiscard.addEventListener("click", () => {
  if (formProposal && !busy) {
    clearField();
    renderFieldControls();
    status.textContent = "Answers discarded. Capture the form to start again.";
  }
});

formApply.addEventListener("click", async () => {
  const accepted = formProposal;
  if (!accepted || busy) return;
  const {target, rows} = accepted;
  const selected = rows.filter(row => row.include.checked);
  if (!selected.length) {
    status.textContent = "Select at least one answer to apply.";
    return;
  }
  for (const row of rows) row.omitted();
  const approvals = selected.map(({item, answer}) => [item.id, answer.value]);
  const attempt = generation;
  applying = true;
  renderBusy(true, false);
  let retry = false;
  try {
    const tab = await activeTab();
    if (attempt !== generation || target !== field || accepted.provider !== provider.value ||
        tab?.id !== target.tabId || tab.url !== target.url) throw new Error();
    const response = await formScript("apply", target, approvals);
    if (attempt !== generation) return;
    const result = response?.result;
    if (response?.documentId !== target.documentId || !result) throw new Error();
    if (!result.applied && !result.stale) {
      const row = rows.find(({item}) => item.id === result.id);
      if (row) row.issue.textContent = result.error;
      status.textContent = result.error;
      retry = true;
    } else {
      const names = (result.applied ?? []).map(id => rows.find(({item}) => item.id === id)?.item.question);
      const stoppedAt = rows.find(({item}) => item.id === result.id)?.item.question;
      const applied = names.length ? `Verified ${names.length} applied: ${names.join("; ")} ` : "";
      const omitted = result.remainingRequired?.length ?
        " Required answers still missing or invalid — " + result.remainingRequired.map(
          id => rows.find(({item}) => item.id === id)?.item.question).join("; ") : "";
      status.textContent = result.error ?
        applied + (stoppedAt ? "Stopped at “" + stoppedAt + "”. " : "") + result.error + omitted :
        `Applied ${names.length} selected answers. ${selected.length === rows.length ? "" : `${rows.length - selected.length} omitted. `}${omitted}`;
    }
  } catch {
    if (attempt === generation) status.textContent = "The form changed or the outcome could not be verified. Check the site and capture the form again.";
  } finally {
    applying = false;
    if (attempt === generation) {
      if (!retry) clearField();
      renderBusy(false);
    } else renderFieldControls();
  }
});

editDiscard.addEventListener("click", () => {
  if (!proposal || busy) return;
  if (proposal.target.replySent) clearField();
  else clearProposal();
  renderFieldControls();
  status.textContent = "Suggestion discarded.";
});

editCopy.addEventListener("click", async () => {
  if (busy || !proposal?.target.rich) return;
  const current = proposal;
  try {
    if (current.target.replySent) {
      try {
        await verifyField(current.target);
      } catch {
        if (current === proposal) {
          clearField();
          renderFieldControls();
          status.textContent = "The reply changed. Capture it again.";
        }
        return;
      }
      if (proposal !== current || busy) return;
    }
    await navigator.clipboard.writeText(current.replacement);
    if (proposal === current) {
      status.textContent = current.target.selected
        ? "Copied. Select the original passage in the draft and press ⌘V to replace it."
        : "Copied. Paste the suggestion into the editor.";
    }
  } catch {
    if (proposal === current) status.textContent = "Could not copy automatically. Select the suggested text and copy it.";
  }
});

function draftEditIssue(target, replacement) {
  if (target.replySent && !target.selected) return "Copy the reply and paste it into your draft to protect existing history.";
  if (target.editIssue) return target.editIssue;
  if (!target.richEdit || (!target.selected && target.text !== "")) return "Review the suggestion before copying it.";
  if (!replacement.trim()) return "Direct editing requires a nonempty replacement.";
  if (replacement === target.text) return "The suggestion matches the selected text. No change is needed.";
  if (target.fullLines === false && replacement.includes("\n")) return "Select complete paragraphs to apply a multiline suggestion.";
  return null;
}

editApply.addEventListener("click", async () => {
  const accepted = proposal;
  if (!accepted || busy || accepted.target !== field || !canSuggest(accepted.target)) return;
  if (accepted.target.rich && draftEditIssue(accepted.target, accepted.replacement)) return;
  const { target, replacement } = accepted;
  let keepCopy = Boolean(target.rich);
  const attempt = generation;
  applying = true;
  renderBusy(true, false);
  clearProposal();
  try {
    const tab = await activeTab();
    if (attempt !== generation || target !== field || accepted.provider !== provider.value ||
        tab?.id !== target.tabId || tab.url !== target.url) throw new Error();
    const injection = target.colabEdit ? await colabScript(target, "apply", replacement) :
      target.overleafEdit ? await overleafScript(target, "apply", replacement) :
        await fieldScript("apply", target, replacement);
    if (injection?.documentId !== target.documentId) throw new Error();
    const { result } = injection ?? {};
    if (attempt !== generation) return;
    if (!result?.applied) {
      status.textContent = target.colabEdit ? colabMessage(result?.issue ?? "colab_stale") :
        target.overleafEdit && result?.issue ? overleafCaptureMessage(result.issue) :
        result?.error || "The field or page changed. Capture it again.";
    } else if (target.rich) {
      keepCopy = !result.retained;
      status.textContent = result.retained ? "Applied. Check draft autosave in the editor." :
        "Could not verify the replacement. Check the draft before pasting or retrying.";
    } else {
      status.textContent = result.retained ? "Applied. The field contains the approved text." :
        "The edit was sent. The site changed the field after receiving it.";
    }
  } catch {
    if (attempt === generation) status.textContent = "The field or page changed, or the outcome could not be verified. Check the field before trying again.";
  } finally {
    applying = false;
    if (attempt === generation) {
      clearField();
      if (keepCopy && !target.replySent) {
        proposal = accepted;
        editReplacement.textContent = replacement;
        editApply.hidden = true;
        editReview.hidden = false;
      }
    }
    if (attempt === generation) renderBusy(false);
    else renderFieldControls();
  }
});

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
  localAccess.hidden = provider.value !== "agy";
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
  projectClear.hidden = projectStatus.hidden = !project;
  projectStatus.textContent = project ? project.directory.name : "";
}

projectChoose.addEventListener("click", async () => {
  if (busy || !canPickProject) return;
  const attempt = generation;
  const version = attachmentVersion;
  renderBusy(true, false);
  try {
    const [directory, tab] = await Promise.all([window.showDirectoryPicker({ mode: "read" }), activeTab()]);
    const current = await activeTab();
    if (attempt !== generation || version !== attachmentVersion) return;
    const origin = originOf(tab?.url);
    if (tab?.id == null || current?.id !== tab.id || originOf(current.url) !== origin ||
        !/^https?:/.test(tab.url ?? "")) throw new Error(tabHint);
    project = { directory, tabId: tab.id, origin };
    newChat("Project folder selected. Use Attach file to choose a file from it.");
  } catch (error) {
    if (attempt === generation && version === attachmentVersion && error.name !== "AbortError") {
      status.textContent = error.message === tabHint ? tabHint : "The browser could not open that project folder.";
    }
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

projectFile.addEventListener("click", async () => {
  if (busy || field?.formCapture || proposal || siteApproval) return;
  if (typeof window.showOpenFilePicker !== "function") {
    status.textContent = "The file picker is unavailable in this browser.";
    return;
  }
  const attempt = generation;
  const version = attachmentVersion;
  const directory = project?.directory;
  renderBusy(true, false);
  try {
    const [handle] = await window.showOpenFilePicker({ ...(directory ? { startIn: directory } : {}),
      types: [{ description: "Text files", accept: { "text/plain": TEXT_EXTENSIONS } }],
      excludeAcceptAllOption: true });
    if (!handle || attempt !== generation || version !== attachmentVersion) return;
    const file = directory ? undefined : await handle.getFile();
    const selected = directory ? await readProjectAttachment(directory, handle) :
      { attachment: await readAttachment(file), label: file.name, size: file.size };
    if (attempt !== generation || version !== attachmentVersion) return;
    clearAttachment();
    showAttachment(selected.attachment, selected.label, selected.size);
  } catch (error) {
    if (attempt === generation && version === attachmentVersion && error.name !== "AbortError") {
      status.textContent = error instanceof Error ? error.message : "The browser could not read that file.";
    }
  } finally {
    if (attempt === generation) renderBusy(false);
  }
});

projectClear.addEventListener("click", () => {
  project = undefined;
  newChat("Project closed. Start a new chat.");
  question.focus();
});

function renderBusy(active, canCancel = active) {
  busy = active;
  cancel.hidden = !canCancel;
  cancel.disabled = false;
  setSettingsBusy(active, Boolean(scope && provider.value !== "codex"));
  document.querySelector("#settings-lock").hidden = !scope || provider.value === "codex";
  provider.disabled = active;
  fileRemove.disabled = active;
  projectChoose.disabled = projectFile.disabled = projectClear.disabled = active;
  renderProject();
  updateSessionNote();
  renderFieldControls();
}

async function checkProviderInstallation() {
  const name = provider.value;
  const attempt = generation;
  try {
    const result = await chrome.runtime.sendNativeMessage(host, { type: "capabilities", checkProvider: name });
    if (result?.type === "capabilities" && result.diagnostic === "cli_not_found" &&
        attempt === generation && !busy && !scope && !status.textContent) {
      status.textContent = providerError(name, result.diagnostic);
    }
  } catch {
    // Older or disconnected helpers still use the normal Send error path.
  }
}

function selectProvider(name, models) {
  provider.value = name;
  if (models) restoreModels(name, models);
  else resetModels(name);
  modelsReady = models?.catalog ? Promise.resolve() : undefined;
  renderProvider();
}

provider.addEventListener("change", () => {
  chats.drop(activeId);
  project = undefined;
  modelSettings.open = false;
  preferredProvider = provider.value;
  selectProvider(preferredProvider);
  newChat();
  void checkProviderInstallation();
});

function resetTurnContext(preserveAttachment = false, preserveField = false) {
  generation += 1;
  const previousEdit = editConnection;
  editConnection = editTurn = undefined;
  previousEdit?.disconnect();
  if (preserveField) clearProposal();
  else clearField();
  if (!preserveAttachment) clearAttachment();
}

function disconnectChat() {
  const previous = port;
  port = scope = reply = undefined;
  chats.close(previous);
  updateSessionNote();
}

function newChat(message = "", preserveAttachment = false, preserveField = false) {
  resetTurnContext(preserveAttachment, preserveField);
  disconnectChat();
  containsRichDraft = false;
  transcript.replaceChildren();
  status.textContent = message;
  renderBusy(false);
}

function nearTranscriptEnd() {
  return transcript.scrollHeight - transcript.clientHeight - transcript.scrollTop < 32;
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
  // Make room for the next question and answer as a pair.
  if (role === "You" && transcript.children.length >= 2 * maxExchanges) {
    transcript.replaceChildren(...Array.from(transcript.children).slice(2));
    scope.trimmed = true;
  }
  transcript.append(article);
  transcript.scrollTop = transcript.scrollHeight;
  return text;
}

// This function executes in the authorized tab's isolated world.
function readPage(excluded, mail) {
  if (!["http:", "https:"].includes(location.protocol) || !document.body) return null;
  const selected = window.getSelection();
  const fields = [...document.querySelectorAll(excluded)];
  const range = selected?.rangeCount === 1 && !selected.isCollapsed ? selected.getRangeAt(0) : null;
  if (range && fields.some(field => range.intersectsNode(field))) {
    return { error: "The selection touches a field or private area. Select ordinary page text or capture a supported field." };
  }
  const selection = range ? selected.toString().trim() : "";
  if (range && !selection) return { error: "The selection has no readable text. Select text or clear the selection." };
  const mailbox = mail.includes(location.hostname);
  if (mailbox && !selection) return { error: "Select a message or capture a reply before asking about mail." };
  let bodyText = "";
  if (!selection) {
    // Keep normal rendered text when there are no editable or explicitly private
    // regions. On forms, read rendered subtrees that do not contain such regions.
    const mixed = new Set();
    for (const field of fields) {
      for (let parent = field.parentElement; parent && !mixed.has(parent); parent = parent.parentElement) mixed.add(parent);
    }
    const parts = [];
    let length = 0;
    const nodes = [document.body];
    while (nodes.length && length < 24000) {
      const node = nodes.pop();
      if (node.nodeType === Node.TEXT_NODE) {
        parts.push(node.data);
        length += node.data.length;
      } else if (node instanceof HTMLElement && !node.matches(excluded) &&
          getComputedStyle(node).display !== "none" && getComputedStyle(node).visibility === "visible") {
        if (mixed.has(node)) {
          for (let child = node.lastChild; child; child = child.previousSibling) nodes.push(child);
        } else if (node.innerText) {
          parts.push(node.innerText);
          length += node.innerText.length;
        }
      }
    }
    bodyText = parts.join("\n").trim();
  }
  return {
    source: selection ? "selection" : "page",
    title: mailbox ? "Mail selection" : document.title.slice(0, 300).toWellFormed(),
    origin: location.origin.slice(0, 2048),
    text: (selection || bodyText).slice(0, 24000).toWellFormed(),
  };
}

function originOf(url) {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

function website(url) {
  if (!/^https?:\/\//.test(url ?? "")) return undefined;
  try {
    return new URL(url);
  } catch {
    return undefined;
  }
}

function matchesWebsite(pattern, url) {
  if (pattern === "<all_urls>") return true;
  const match = /^(https?|\*):\/\/(\[[^\]]+\]|[^/:]+)(?::(\d+|\*))?\//.exec(pattern);
  if (!match) return false;
  const [, scheme, host, port] = match;
  if (scheme !== "*" && url.protocol !== scheme + ":") return false;
  if (port && port !== "*" && port !== (url.port || (url.protocol === "https:" ? "443" : "80"))) return false;
  return host === "*" || host === url.hostname ||
    (host.startsWith("*.") && (host.slice(2) === url.hostname || url.hostname.endsWith(host.slice(1))));
}

function renderSiteAccess() {
  const origins = grantedOrigins ?? [];
  const broad = origins.filter(pattern => allWebsites.includes(pattern) ||
    pattern === "*://*/*" || pattern === "<all_urls>");
  const all = allWebsites.every(pattern => broad.includes(pattern)) ||
    broad.includes("*://*/*") || broad.includes("<all_urls>");
  const url = website(pageTab?.url);
  const saved = url && origins.some(pattern => matchesWebsite(pattern, url));
  // A saved grant alone does not mean the browser permits this page.
  if (preview) {
    accessMode.textContent = all ? "All sites allowed" : saved ? "Site remembered" : "Temporary access";
  }
  rememberSite.hidden = !rememberPattern || Boolean(saved);
  rememberSite.disabled = changingAccess || !grantedOrigins;
  if (rememberPattern) rememberSite.textContent = `Remember ${url.hostname}`;
  allowAllSites.hidden = all;
  allowAllSites.disabled = changingAccess || !grantedOrigins;

  const grants = origins.filter(pattern => !all || !broad.includes(pattern))
    .map(pattern => ({ label: pattern.replace(/\/\*$/, ""), patterns: [pattern] }));
  if (all) grants.unshift({ label: "All websites", patterns: broad });
  siteGrants.hidden = !grants.length;
  siteGrants.replaceChildren(...grants.map(({ label, patterns }) => {
    const row = document.createElement("li");
    const site = document.createElement("span");
    site.textContent = label;
    const revoke = document.createElement("button");
    revoke.type = "button";
    revoke.textContent = "Revoke";
    revoke.setAttribute("aria-label", `Revoke access to ${label}`);
    revoke.disabled = changingAccess;
    revoke.addEventListener("click", () => {
      if (patterns.every(pattern => grantedOrigins?.includes(pattern))) return changeSiteAccess("remove", patterns);
    });
    row.append(site, revoke);
    return row;
  }));
}

async function changeSiteAccess(action, origins) {
  if (changingAccess) return;
  changingAccess = true;
  accessStatus.textContent = "";
  try {
    // Request directly from the click handler to preserve the browser's user gesture.
    const change = chrome.permissions[action]({ origins });
    renderSiteAccess();
    if (!await change) {
      accessStatus.textContent = action === "request" ? "Access wasn’t granted." : "Access couldn’t be revoked.";
    }
  } catch {
    accessStatus.textContent = "The browser couldn’t change site access.";
  } finally {
    changingAccess = false;
    void refreshPreview();
  }
}

rememberSite.addEventListener("click", () => {
  if (rememberPattern && !rememberSite.hidden && !rememberSite.disabled) return changeSiteAccess("request", [rememberPattern]);
});
allowAllSites.addEventListener("click", () => {
  if (!allowAllSites.hidden && !allowAllSites.disabled) return changeSiteAccess("request", allWebsites);
});

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, windowId: await panelWindow });
  return tab;
}

function showContext(source, text) {
  delete contextText.dataset.emptyField;
  contextSource.textContent = source;
  contextText.textContent = text;
  setContextCollapsed(false);
}

function setContextCollapsed(collapsed) {
  contextText.hidden = collapsed;
  contextExpand.setAttribute("aria-expanded", String(!collapsed));
  contextExpand.textContent = collapsed ? "View captured text" : "Hide captured text";
}

contextExpand.addEventListener("click", () => setContextCollapsed(!contextText.hidden));

function clearPreview(text, accessLabel = "No access") {
  previewVersion += 1;
  const previous = preview;
  preview = undefined;
  rememberPattern = undefined;
  rememberSite.hidden = true;
  accessMode.textContent = accessLabel;
  previous?.disconnect();
  if (!fieldOnly) showContext("Page context", text);
}

async function refreshPreview(loading = false) {
  clearPreview(loading ? "Waiting for the page to load…" : "Checking the current tab…", "Checking access");
  const version = previewVersion;
  try {
    const [tab, grants] = await Promise.all([
      activeTab(),
      chrome.permissions.getAll().catch(() => undefined),
    ]);
    if (version !== previewVersion) return;
    if (activeId !== undefined && tab && activeId !== tab.id) return;
    activeId = tab?.id;
    pageTab = tab;
    grantedOrigins = grants && (grants.origins ?? [])
      .filter(pattern => /^(https?|\*):\/\//.test(pattern) || pattern === "<all_urls>").sort();
    renderSiteAccess();
    if (loading || tab?.status === "loading") {
      if (!fieldOnly) showContext("Page context", "Waiting for the page to load…");
      return;
    }
    if (tab?.id == null || !tab.url) {
      chats.drop(activeId);
      accessMode.textContent = "No access";
      if (!fieldOnly) showContext("Page context", tabHint);
      return;
    }
    const url = website(tab.url);
    if (!url) throw new Error(restrictedPage);
    const [injection] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: installPreview,
      args: [previewChannel, excludedPageFields],
    });
    if (version !== previewVersion) return;
    if (!injection?.documentId || injection.result !== tab.url) throw new Error(restrictedPage);
    const connection = chrome.tabs.connect(tab.id, { name: previewChannel, documentId: injection.documentId });
    preview = connection;
    restoreChat(tab);
    if (!url.hostname.includes("*")) rememberPattern = `${url.protocol}//${url.hostname}/*`;
    renderSiteAccess();
    connection.onMessage.addListener(({ selection, title, blocked }) => {
      if (preview !== connection || fieldOnly) return;
      if (blocked) showContext("Selection unavailable", "The selection touches a field or private area.");
      else if (selection) showContext("Selection", selection);
      else if (mailHosts.includes(url.hostname)) showContext("Mail", "Select a message or capture a reply to include conversation context.");
      else showContext("Page text", title || originOf(tab.url));
    });
    connection.onDisconnect.addListener(() => {
      // Read lastError even if this port is obsolete.
      void chrome.runtime.lastError;
      if (preview === connection) clearPreview(restrictedPage);
    });
  } catch {
    if (version === previewVersion) {
      chats.drop(activeId);
      clearPreview(restrictedPage);
    }
  }
}

async function capture(tab) {
  if (tab?.id == null || !tab.url) throw new Error(tabHint);
  if (!website(tab.url)) throw new Error(restrictedPage);
  let result;
  try {
    [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: readPage,
      args: [excludedPageFields, mailHosts],
    });
  } catch {
    throw new Error(`This page is unavailable. ${tabHint}`);
  }
  const current = await activeTab();
  if (current?.id !== tab.id || current.url !== tab.url) {
    throw new Error("The active page changed. Send again to use the current page.");
  }
  const page = result?.result;
  if (page?.error) throw new Error(page.error);
  if (mailHosts.includes(new URL(tab.url).hostname) && page?.source !== "selection") {
    throw new Error("Select a message or capture a reply before asking about mail.");
  }
  if (!page?.text) throw new Error("This page has no readable text. Choose another web page.");
  if (originOf(tab.url) !== page.origin) {
    throw new Error("The active page changed. Send again to use the current page.");
  }
  return { tabId: tab.id, page };
}

function currentConnection(isolated) {
  return isolated ? editConnection : port;
}

function connect(providerName, isolated) {
  chats.reserve(Number(Boolean(port)) + Number(Boolean(editConnection)));
  const connection = chrome.runtime.connectNative(host);
  connection.onMessage.addListener(async (message) => {
    if (currentConnection(isolated) !== connection) return;
    if (message.type === "capabilities" && message.attachment === attachmentProtocol) {
      connectionCapabilities.set(connection, message);
    } else if (message.type === "delta" && (isolated ? editTurn : reply) && !cancel.disabled) {
      const follow = nearTranscriptEnd();
      if (isolated) {
        if (typeof message.text !== "string" || editTurn.text.length + message.text.length > 160000) {
          editConnection = editTurn = undefined;
          connection.disconnect();
          if (field?.replySent) clearField();
          status.textContent = "The provider’s edit response exceeded the supported format.";
          renderBusy(false);
          return;
        }
        editTurn.text += message.text;
      } else reply.append(message.text);
      status.textContent = `${providerLabel(providerName)} is responding…`;
      if (follow) transcript.scrollTop = transcript.scrollHeight;
    } else if ((message.type === "done" || message.type === "error") &&
        (isolated ? editTurn : reply || (!busy && !editConnection))) {
      const label = message.status === "interrupted" ? "Cancelled." : "Answer complete.";
      status.textContent = providerError(providerName, message.diagnostic) || message.message || label;
      if (isolated) {
        const { target, text, facts } = editTurn;
        const completed = message.type === "done" && message.status === "completed" && !cancel.disabled && target === field;
        const matches = completed && facts ? parseFormMatches(text, target.formCapture, facts) : undefined;
        let replacement = completed && !facts ? parseEdit(text, target) : undefined;
        let staleReply = false;
        if (target.replySent && completed) {
          if (!replacement?.trim()) replacement = undefined;
          try {
            await verifyField(target);
          } catch {
            if (editConnection !== connection) return;
            staleReply = true;
            replacement = undefined;
          }
          if (editConnection !== connection || target !== field) return;
        }
        if (replacement !== undefined && target.colabEdit && target.colabSnapshot.eol === "\r\n") {
          replacement = replacement.replaceAll("\n", "\r\n");
        }
        editTurn = undefined;
        if (staleReply || (target.replySent && cancel.disabled)) {
          status.textContent = "The conversation changed. Capture the reply again.";
        } else if (matches) {
          renderFormReview(target, matches, providerName);
          status.textContent = "Review each answer and its source before applying.";
        } else if (replacement !== undefined) {
          proposal = { target, replacement, provider: providerName };
          const label = target.label || target.page.title;
          editTarget.hidden = Boolean(target.rich);
          editTarget.textContent = target.rich ? "" :
            `Apply the replacement from ${providerLabel(providerName)} to ${label} on ${target.page.origin}. The site can receive the text immediately.`;
          document.querySelector("#original-section").hidden = Boolean(target.rich);
          editOriginal.textContent = target.rich ? "" : target.text;
          editReplacement.textContent = replacement;
          const issue = target.rich ? draftEditIssue(target, replacement) : null;
          editApply.hidden = Boolean(issue);
          editCopy.hidden = !target.rich;
          editReview.hidden = false;
          status.textContent = issue || (target.outlookPaste ? "Review before applying. Outlook may autosave immediately." :
            target.rich ? "Review before applying. Gmail may autosave immediately." :
            "Review the exact replacement before applying.");
        } else if (message.type === "done" && message.status === "completed" && !cancel.disabled) {
          status.textContent = facts ? "The provider returned invalid form matches. Capture the form and try again." :
            "The provider did not return a supported replacement.";
        }
        const cancelled = cancel.disabled;
        if (cancelled) status.textContent = "Cancelled.";
        if (!proposal && !formProposal) clearField();
        else setContextCollapsed(true);
        editConnection = undefined;
        connection.disconnect();
      } else {
        const completed = message.type === "done" && message.status === "completed" && !cancel.disabled;
        const follow = nearTranscriptEnd();
        if (reply && !reply.textContent) reply.textContent = status.textContent;
        else if (reply && completed) formatReply(reply);
        if (reply && completed && (largeSource(field) || field?.reference)) sharedSource.set(field, connection);
        if (reply && completed && field) setContextCollapsed(true);
        if (reply && follow) transcript.scrollTop = transcript.scrollHeight;
        if (reply) chats.idle(connection);
        reply = undefined;
      }
      renderBusy(false);
      if (!isolated && (message.type === "error" || (providerName === "claude" && message.status === "interrupted"))) {
        port = undefined;
        chats.close(connection);
        updateSessionNote();
      }
    }
  });
  connection.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    chats.disconnected(connection);
    if (currentConnection(isolated) !== connection) return;
    if (isolated) editConnection = undefined;
    else port = undefined;
    updateSessionNote();
    if (!isolated && editConnection) return;
    const wasEditing = isolated && Boolean(editTurn);
    if (wasEditing) {
      editTurn = undefined;
      clearField();
    }
    status.textContent = error ? `Helper: ${error.message}` : "Helper disconnected.";
    if (reply && !reply.textContent) reply.textContent = status.textContent;
    const wasResponding = Boolean(reply);
    reply = undefined;
    if (!busy || wasResponding || wasEditing) renderBusy(false);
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

    connectionCapabilities.set(connection, selected);
    // The user submitted this Ask. Grant consent only on its negotiated port.
    await verifyCurrent(connection);
    checkConnection(connection);
    const granted = await exchange(connection, { type: "consent", provider: name, grant: true, ...(Object.keys(settings).length ? { settings } : {}) },
      message => message?.type === "consent", timeout);
    if (granted.provider !== name || granted.granted !== true) throw new Error();
  } catch (error) {
    const warning = providerError(name, error);
    if (warning) throw new Error(warning);
    if (error?.message) throw error;
    throw new Error(`The ContextBridge helper could not start an Ask chat with ${label}. Check that your CLI is available and the helper is up to date.`);
  }

  await verifyCurrent(connection);
  confirmedProviders.set(connection, name);
}

function negotiateAttachment(connection) {
  return requireAttachmentSupport(() => exchange(connection, { type: "hello" },
    message => message?.type === "capabilities"));
}

async function submitTurn(intent = "ask") {
  const batch = intent === "form";
  const isolated = intent !== "ask";
  const selectedField = field;
  const reference = selectedField?.reference;
  const large = largeSource(selectedField);
  const reuse = !isolated && reuseSource(selectedField);
  const preview = selectedField?.replyPreview;
  if (selectedField?.replySent || (preview && (intent !== "edit" || attachment))) return;
  const prepared = batch ? formPrepared : undefined;
  if (batch !== Boolean(selectedField?.formCapture) ||
      (batch && (!prepared || formFacts.value !== prepared.draft))) return;
  const draft = question.value;
  const prompt = batch ? "Match supplied facts to the captured form" : draft.trim().toWellFormed();
  if (busy || !prompt || proposal || siteApproval || formProposal) return;
  if (chats.parked.has(activeId)) {
    status.textContent = "Wait for the tab preview before sending.";
    return;
  }
  if (intent === "edit" && !canSuggest(selectedField)) return;
  if (fieldOnly && !selectedField) {
    status.textContent = "Capture a supported field before sending.";
    return;
  }
  const selectedProvider = Object.hasOwn(providerProtocols, provider.value) ? provider.value : "codex";
  const selectedAttachment = batch ? undefined : attachment;
  const selectedLabel = attachmentLabel;
  let selectedVersion = attachmentVersion;
  let attempt = generation;
  let newConnection;
  if (!isolated && port) chats.stopTimer(port);
  renderBusy(true, false);
  status.textContent = "Preparing your question…";
  try {
    if (selectedProvider === "codex") await (modelsReady ??= loadModels(host));
    await pendingModels();
    if (attempt !== generation) return;
    const tab = await activeTab();
    const pageURL = tab?.url;
    if (attempt !== generation) return;
    if (chats.parked.has(tab?.id)) throw new Error("Wait for the tab preview before sending.");
    const settings = turnSettings();
    if (selectedField) await verifyField(selectedField);
    const { tabId, page: capturedPage } = selectedField ?? await capture(tab);
    let page = capturedPage;
    if (batch) page = { ...capturedPage, text: prepared.text };
    if (preview) page = { ...capturedPage, title: "Email reply", text: replyPayload(selectedField.text, preview.included) };
    if (attempt !== generation) return;
    if (project && (project.tabId !== tabId || project.origin !== page.origin)) {
      project = undefined;
      newChat("The page changed. Choose the project folder again to use project context.");
      return;
    }
    if (!isolated && scope && (scope.tabId !== tabId || scope.key !== chatKey(pageURL))) {
      if (selectedAttachment) {
        newChat("The page changed. Select the file again and resend.");
        return;
      }
      newChat("", false, Boolean(selectedField));
      attempt = generation;
      selectedVersion = attachmentVersion;
      renderBusy(true, false);
    }
    if (!isolated && scope && !port) {
      // A disconnected helper lost the old conversation, but the page is unchanged.
      newChat("", true, Boolean(selectedField));
      attempt = generation;
      renderBusy(true, false);
    }
    if (reuse && !reuseSource(selectedField)) {
      throw new Error("The session ended. Send again to share the full source with a new session.");
    }
    if (reference) {
      page = reuse ? { ...page, title: "Overleaf selection · use the previously shared file" } :
        { ...page, ...reference, overleaf: true, title: "Overleaf selection (text) with read-only context (before and after)" };
    } else if (large) {
      page = reuse ? { ...page, text: "Refer to the unchanged Overleaf source previously shared in this chat." } :
        { ...page, overleaf: true };
    }
    let instruction = prompt;
    if (batch) instruction = formMatchPrompt;
    else if (preview) instruction = replyRequest(prompt);
    else if (isolated) instruction = editRequest(prompt, selectedField);
    const request = { type: "ask", question: instruction,
      page, ...(selectedProvider === "codex" ? settings : {}),
      ...(selectedAttachment ? { attachment: selectedAttachment } : {}) };
    if (!fitsNativeMessage(request)) {
      throw new Error(reference ? "The message is too large. Uncheck full file context or remove attachments." :
        "The message is too large to send. Reduce the question or page selection.");
    }

    function checkConnection(connection) {
      if (attempt !== generation) throw new Error("The chat changed. Send again.");
      if (selectedVersion !== attachmentVersion) throw new Error("The page or attachment changed. Send again.");
      if (!connection || currentConnection(isolated) !== connection) throw new Error("The helper disconnected. Send again.");
    }

    async function verifyCurrent(connection) {
      const current = await activeTab();
      if (current?.id !== tabId || current.url !== pageURL) throw new Error("The active page changed. Send again.");
      checkConnection(connection);
    }

    if (selectedVersion !== attachmentVersion) throw new Error("The page or attachment changed. Send again.");
    if (!currentConnection(isolated)) {
      newConnection = connect(selectedProvider, isolated);
      if (isolated) editConnection = newConnection;
      else port = newConnection;
      if (selectedProvider !== "codex") {
        await negotiateProvider(newConnection, selectedProvider, verifyCurrent, checkConnection, settings);
      } else if (selectedAttachment || large || reference) {
        await negotiateAttachment(newConnection);
        await verifyCurrent(newConnection);
      }
    }
    const connection = newConnection ?? currentConnection(isolated);
    checkConnection(connection);
    if (selectedProvider !== "codex" && confirmedProviders.get(connection) !== selectedProvider) {
      throw new Error(`The helper did not confirm Ask support for ${providerLabel(selectedProvider)}.`);
    }
    if (reference && connectionCapabilities.get(connection)?.overleafReference !== true) {
      throw new Error("Update the helper and start a new chat to include the full file as context.");
    }
    if (large && connectionCapabilities.get(connection)?.overleafLarge !== true) {
      throw new Error("Update the ContextBridge helper and start a new chat to send large Overleaf sources.");
    }
    if (selectedAttachment && !connectionCapabilities.get(connection)) {
      throw new Error("This chat helper does not confirm attachment support. Start a new chat to attach a file.");
    }
    if (selectedField) await verifyField(selectedField);
    await verifyCurrent(connection);
    if (isolated) {
      editTurn = { target: selectedField, text: "", facts: prepared?.facts };
    }
    connection.postMessage(request);
    if (preview) {
      selectedField.replySent = true;
      selectedField.replyPreview = undefined;
    }
    if (!isolated) {
      chats.limit(1);
      containsRichDraft ||= Boolean(selectedField?.rich);
      scope = { tabId, origin: page.origin, key: chatKey(pageURL), rich: Boolean(selectedField?.rich) };
      appendMessage("You", prompt, `${page.source === "field" ? page.title : (page.source === "selection" ? "Selection" : "Page text") + " · " + (page.title || page.origin)}${selectedAttachment ? ` · File: ${selectedLabel}` : ""}`);
      reply = appendMessage(providerLabel(selectedProvider), "");
    }
    if (!batch && question.value === draft) question.value = "";
    clearAttachment();
    renderBusy(true);
    status.textContent = `Waiting for ${providerLabel(selectedProvider)}…`;
  } catch (error) {
    if (attempt !== generation) return;
    if (newConnection && currentConnection(isolated) === newConnection) {
      if (isolated) editConnection = undefined;
      else port = undefined;
      newConnection.disconnect();
    }
    if (isolated) editTurn = undefined;
    else if (port) chats.idle(port);
    if (selectedField && error.message.includes("Capture it again")) clearField();
    status.textContent = error.message;
    renderBusy(false);
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void submitTurn(event.submitter === suggestEdit ? "edit" : "ask");
});
formMatch.addEventListener("click", () => void submitTurn("form"));

question.addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey || event.altKey ||
      event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  const action = field?.rich ? suggestEdit : send;
  if (!event.repeat && !busy && !action.disabled && !action.hidden) form.requestSubmit(action);
});

cancel.addEventListener("click", () => {
  cancel.disabled = true;
  status.textContent = "Cancelling…";
  try {
    (editConnection ?? port)?.postMessage({ type: "cancel" });
  } catch {
    if (editConnection) {
      const previous = editConnection;
      editConnection = editTurn = undefined;
      previous.disconnect();
      if (field?.replySent) clearField();
      status.textContent = "Helper disconnected.";
      renderBusy(false);
    } else newChat("Helper disconnected.");
  }
});
reset.addEventListener("click", () => {
  if (applying) return;
  chats.drop(activeId);
  newChat();
  question.focus();
});

// Same-origin navigation normally keeps Ask. Mail thread routes and research
// projects need narrower boundaries, including Gmail's fragment-based routes.
function chatKey(url) {
  const page = website(url);
  if (!page) return null;
  if (mailHosts.includes(page.hostname)) return page.href;
  if (isColabSite(url) || isOverleafProject(url)) return page.origin + page.pathname;
  return page.origin;
}

function parkChat() {
  if (!scope || containsRichDraft || project) return;
  transcript.querySelector("dialog[open]")?.close();
  if (reply) {
    // No background generation. Keep partial text but never reuse this connection.
    reply.append("\n[Stopped on tab switch]");
    const previous = port;
    port = undefined;
    chats.close(previous);
  }
  chats.park({
    scope, port, provider: provider.value, models: modelSnapshot(), fieldOnly,
    messages: Array.from(transcript.children), scrollTop: transcript.scrollTop,
  });
  scope = port = reply = undefined;
}

// Called only after a successful, current preview injection in the destination.
function restoreChat(tab) {
  // A user action during the asynchronous preview must win over restoration.
  if (busy || scope || fieldOnly || project || attachment || editConnection) {
    chats.drop(tab.id);
    return;
  }
  const saved = chats.take(tab.id, chatKey(tab.url));
  if (!saved) return;
  selectProvider(saved.provider, saved.models);
  scope = saved.scope;
  port = saved.port;
  fieldOnly = saved.fieldOnly;
  if (fieldOnly) showContext("Field context", "Capture a supported field to continue.");
  transcript.replaceChildren(...saved.messages);
  status.textContent = port ? "Restored · " + providerLabel(saved.provider) : "";
  renderBusy(false);
  transcript.scrollTop = saved.scrollTop;
}

function activeTabChanged(tabId) {
  if (activeId !== tabId) {
    const hadField = fieldOnly;
    parkChat();
    if (provider.value !== preferredProvider) selectProvider(preferredProvider);
    project = undefined;
    question.value = "";
    modelSettings.open = false;
    fieldOnly = false;
    activeId = tabId;
    newChat(hadField ? "The active tab changed. Capture a field to continue." : "");
  }
  void refreshPreview();
}

chrome.tabs.onActivated.addListener(async ({ windowId, tabId }) => {
  if (windowId === await panelWindow) activeTabChanged(tabId);
});

function forgetTab(tabId) {
  chats.drop(tabId);
  if (activeId !== tabId) return;
  activeId = undefined;
  project = undefined;
  question.value = "";
  fieldOnly = false;
  newChat();
  clearPreview(tabHint);
}

chrome.tabs.onRemoved.addListener(forgetTab);
chrome.tabs.onDetached.addListener(forgetTab);
chrome.tabs.onReplaced.addListener((tabId, previousId) => {
  const current = activeId === previousId;
  forgetTab(previousId);
  if (current) activeTabChanged(tabId);
});
chrome.tabs.onUpdated.addListener(async (tabId, change, tab) => {
  if ((!change.url && !change.status) || tab.windowId !== await panelWindow) return;
  const url = change.url || tab.url;
  // The new URL may be hidden after activeTab is revoked. Wait for a
  // completed navigation before treating a missing URL as a scope change.
  const saved = chats.parked.get(tabId);
  const checkScope = Boolean(url) || change.status === "complete";
  const navigating = change.url || change.status === "loading";
  if (saved && ((navigating && saved.fieldOnly) || (checkScope && saved.scope.key !== chatKey(url)))) {
    chats.drop(tabId);
  }
  if (project?.tabId === tabId && checkScope &&
      originOf(url) !== project.origin) {
    project = undefined;
    newChat();
  } else if (scope?.tabId === tabId && checkScope && chatKey(url) !== scope.key) {
    question.value = "";
    newChat();
  }
  if (!tab.active || (activeId !== undefined && tabId !== activeId)) return;
  // Navigation can revoke activeTab before the new URL becomes visible.
  if (navigating) {
    if (fieldOnly || scope?.rich) newChat("The page changed. Capture a field to continue.");
    clearAttachment();
  }
  void refreshPreview(change.status === "loading");
});
chrome.runtime.onMessage.addListener((message, sender) => {
  if (message.type === "mail-context-stale" && field?.mailSite && !applying &&
      sender.tab?.id === field.tabId && sender.documentId === field.documentId && message.token === field.token) {
    newChat("The conversation changed. Capture the reply again.");
    return;
  }
  if (message.type !== "page-access" || sender.tab) return;
  void panelWindow.then((id) => {
    if (id === message.windowId) void refreshPreview();
  });
});
chrome.permissions.onAdded.addListener(({ origins }) => {
  if (origins?.length) void refreshPreview();
});
chrome.permissions.onRemoved.addListener(({ origins }) => {
  if (!origins?.length) return;
  function revoked(value) {
    const url = website(value);
    return url && origins.some(pattern => matchesWebsite(pattern, url));
  }
  for (const [id, chat] of chats.parked) {
    if (revoked(chat.scope.origin)) chats.drop(id);
  }
  const affected = [pageTab?.id === activeId && pageTab?.url, field?.url, project?.origin, scope?.origin].some(revoked);
  if (affected || (busy && !pageTab?.url)) {
    if (revoked(project?.origin)) project = undefined;
    newChat("Site access changed. Capture the current page again.");
  }
  void refreshPreview();
});

renderProvider();
renderProject();
renderFieldControls();
void checkProviderInstallation();
void refreshPreview();
