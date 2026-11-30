export const previewChannel = "contextbridge-page-preview";

// Runs once per authorized, top-level document in the isolated world.
export function installPreview(channel, excluded) {
  if (globalThis.contextBridgePreviewInstalled || !["http:", "https:"].includes(location.protocol)) return;
  globalThis.contextBridgePreviewInstalled = true;
  chrome.runtime.onConnect.addListener((port) => {
    if (port.name !== channel) return;
    function update() {
      const selected = window.getSelection();
      const range = selected?.rangeCount === 1 && !selected.isCollapsed ? selected.getRangeAt(0) : null;
      const blocked = Boolean(range && Array.from(document.querySelectorAll(excluded)).some(field => range.intersectsNode(field)));
      const selection = range && !blocked ? selected.toString().trim() : "";
      const snippet = selection.length > 280 ? selection.slice(0, 279) + "…" : selection;
      port.postMessage({
        blocked,
        selection: snippet.toWellFormed(),
        title: document.title.slice(0, 300).toWellFormed(),
      });
    }

    document.addEventListener("selectionchange", update);
    port.onDisconnect.addListener(() => document.removeEventListener("selectionchange", update));
    update();
  });
}
