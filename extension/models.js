const model = document.querySelector("#model");
const effort = document.querySelector("#effort");
const status = document.querySelector("#model-status");
const preferenceKey = "codex-model-settings";
let catalog;
let busy = false;

function savedSettings() {
  try {
    return JSON.parse(localStorage.getItem(preferenceKey)) ?? {};
  } catch {
    return {};
  }
}

function saveSettings() {
  localStorage.setItem(preferenceKey, JSON.stringify({ model: model.value, effort: effort.value }));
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

export function setSettingsBusy(active) {
  busy = active;
  model.disabled = active || !catalog;
  effort.disabled = active || !currentModel()?.efforts.length;
}

export function turnSettings() {
  const option = currentModel();
  if (!option) return {};
  // The app server carries overrides forward, so send concrete defaults too.
  return { model: option.id, effort: effort.value || option.defaultEffort || undefined };
}

export async function loadModels(host) {
  try {
    const response = await chrome.runtime.sendNativeMessage(host, { type: "models" });
    const defaultModel = response.models?.find((option) => option.id === response.defaultModel);
    if (response.type !== "models" || !defaultModel) throw new Error("Model catalog unavailable.");
    catalog = response;
    const saved = savedSettings();
    model.replaceChildren(
      new Option(`Default (${defaultModel.label})`, ""),
      ...catalog.models.map((option) => new Option(option.label, option.id)),
    );
    const hasSavedModel = catalog.models.some((option) => option.id === saved.model);
    model.value = hasSavedModel ? saved.model : "";
    renderEffort(!saved.model || hasSavedModel ? saved.effort : "");
  } catch {
    status.textContent = "Model choices unavailable. Chat uses Codex’s default.";
    status.hidden = false;
  }
}

model.addEventListener("change", () => {
  renderEffort(effort.value);
  saveSettings();
});
effort.addEventListener("change", saveSettings);
