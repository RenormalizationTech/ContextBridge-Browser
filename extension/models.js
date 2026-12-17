import { providerError } from "./provider-errors.js";

const model = document.querySelector("#model");
const effort = document.querySelector("#effort");
const status = document.querySelector("#model-status");
const preferenceKey = "codex-model-settings";
let catalog;
let busy = false;
let agent = "codex";
let revision = 0;
let pending;
let loading = false;
let sessionLocked = false;

export function resetModels(name) {
  agent = name;
  revision++;
  pending = catalog = undefined;
  sessionLocked = loading = false;
  status.hidden = true;
  model.replaceChildren(new Option("Default model", ""));
  renderEffort("");
}

export function pendingModels() { return pending; }

function savedSettings() {
  try {
    return JSON.parse(localStorage.getItem(preferenceKey)) ?? {};
  } catch {
    return {};
  }
}

function saveSettings() {
  if (agent === "codex") localStorage.setItem(preferenceKey, JSON.stringify({ model: model.value, effort: effort.value }));
}

function currentModel() {
  return catalog?.models.find((option) => option.id === (model.value || catalog.defaultModel));
}

function renderEffort(preference) {
  const option = currentModel();
  const defaultLabel = option?.defaultEffort ? `Default (${option.defaultEffort})` : "Default effort";
  const levels = option?.efforts ?? [];
  effort.replaceChildren(new Option(defaultLabel, ""), ...levels.map((level) => new Option(level, level)));
  effort.value = levels.includes(preference) ? preference : "";
  setSettingsBusy(busy);
}

export function setSettingsBusy(active, locked = sessionLocked) {
  sessionLocked = locked;
  busy = active;
  model.disabled = active || locked || !catalog;
  effort.disabled = active || locked || loading || !currentModel()?.efforts.length;
}

export function turnSettings() {
  const option = currentModel();
  if (agent !== "codex") return {
    ...(catalog && model.value ? { model: model.value } : {}),
    ...(catalog && effort.value ? { effort: effort.value } : {}),
  };
  if (!option) return {};
  // The app server carries overrides forward, so send concrete defaults too.
  return { model: option.id, effort: effort.value || option.defaultEffort || undefined };
}

function showCatalog(saved) {
  const fallback = catalog.models.find(option => option.id === catalog.defaultModel);
  model.replaceChildren(
    new Option(fallback ? `Default (${fallback.label})` : "CLI default", ""),
    ...catalog.models.filter(o => agent !== "claude" || o.id !== "default")
      .map(o => new Option(o.label, o.id)),
  );
  const hasSaved = catalog.models.some(o => o.id === saved.model);
  model.value = hasSaved ? saved.model : "";
  renderEffort(!saved.model || hasSaved ? saved.effort : "");
}

export function modelSnapshot() {
  return { catalog, model: model.value, effort: effort.value };
}

export function restoreModels(name, saved) {
  resetModels(name);
  catalog = saved.catalog;
  if (catalog) showCatalog(saved);
}

export function loadModels(host) {
  const name = agent;
  const requestId = ++revision;
  const selected = catalog ? model.value : "";
  const selectedEffort = catalog ? effort.value : "";
  loading = true;
  setSettingsBusy(busy);
  const request = name === "codex" ? { type: "models" } : { type: "models", provider: name };
  if (selected && (name === "agy" || name === "copilot")) request.model = selected;
  status.textContent = "Loading CLI choices…";
  status.hidden = false;
  pending = (async () => {
    try {
      const response = await chrome.runtime.sendNativeMessage(host, request);
      if (requestId !== revision) return;
      if (response.type !== "models" || !response.models?.length) {
        status.textContent = providerError(name, response.diagnostic) || "CLI choices unavailable. Reopen settings to retry.";
        return;
      }
      const saved = name === "codex" && !catalog ? savedSettings() : { model: selected, effort: selectedEffort };
      catalog = response;
      showCatalog(saved);
      status.hidden = true;
    } catch {
      if (requestId !== revision) return;
      status.textContent = "CLI choices unavailable. Reopen settings to retry.";
      status.hidden = false;
    } finally {
      if (requestId === revision) {
        loading = false;
        setSettingsBusy(busy);
      }
    }
  })();
  return pending;
}

export function refreshModelEfforts(host) {
  if (agent === "agy" || agent === "copilot") return loadModels(host);
}

model.addEventListener("change", () => {
  renderEffort(effort.value);
  saveSettings();
});
effort.addEventListener("change", saveSettings);
