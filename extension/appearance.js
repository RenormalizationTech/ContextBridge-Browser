// Presentation only. Provider selection and all permission changes stay in panel.js.
const root = document.documentElement;
const theme = document.querySelector("#theme");
const compact = document.querySelector("#compact");
const access = document.querySelector("#site-access");
const accessLink = document.querySelector("#access-link");
const tools = document.querySelector("#tools");
const menus = [document.querySelector("#model-settings"), access, tools];

function applyAppearance() {
  root.dataset.theme = theme.value;
  root.classList.toggle("compact", compact.checked);
}

theme.value = localStorage.getItem("panel-theme") || "system";
compact.checked = localStorage.getItem("panel-compact") === "true";
applyAppearance();
theme.addEventListener("change", () => {
  applyAppearance();
  localStorage.setItem("panel-theme", theme.value);
});
compact.addEventListener("change", () => {
  applyAppearance();
  localStorage.setItem("panel-compact", String(compact.checked));
});

function closeOutside(target) {
  for (const menu of menus) {
    if (!menu.contains(target)) menu.open = false;
  }
}

document.addEventListener("click", event => {
  if (!accessLink.contains(event.target)) closeOutside(event.target);
});
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  const menu = menus.find(item => item.open);
  if (menu) {
    menu.open = false;
    menu.querySelector("summary").focus();
  }
});
for (const menu of menus) {
  menu.addEventListener("toggle", () => {
    if (menu.open) closeOutside(menu);
    if (menu === access) accessLink.setAttribute("aria-expanded", String(access.open));
  });
}
tools.addEventListener("click", event => {
  if (event.target.closest("button")) tools.open = false;
});
accessLink.addEventListener("click", () => {
  access.open = !access.open;
  if (access.open) access.querySelector("summary").focus();
});

const mode = document.querySelector("#site-access-mode");
function updateAccess() {
  document.querySelector("#access-label").textContent = mode.textContent;
}
new MutationObserver(updateAccess).observe(mode, { childList: true });
updateAccess();

const provider = document.querySelector("#provider");
const model = document.querySelector("#model");
const effort = document.querySelector("#effort");
function updateAgent() {
  const labels = [provider, model, effort]
    .filter(select => select.value && select.selectedOptions.length)
    .map(select => select.selectedOptions[0].textContent);
  const label = document.querySelector("#agent-label");
  label.textContent = labels.shift();
  if (labels.length) {
    const detail = document.createElement("small");
    detail.textContent = " · " + labels.join(" · ");
    label.append(detail);
  }
  label.title = label.textContent;
}
const choices = new MutationObserver(updateAgent);
for (const select of [provider, model, effort]) {
  select.addEventListener("change", updateAgent);
  choices.observe(select, { childList: true });
}
updateAgent();
