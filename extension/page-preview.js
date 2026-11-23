export const previewChannel = "contextbridge-page-preview";

// Runs once per authorized, top-level document in the isolated world.
export function installPreview(channel) {
  if (globalThis.contextBridgePreviewInstalled || !["http:", "https:"].includes(location.protocol)) return;
  globalThis.contextBridgePreviewInstalled = true;
  chrome.runtime.onConnect.addListener((port) => {
    if (port.name !== channel) return;
    function update() {
      const selection = window.getSelection()?.toString().trim() || "";
      const snippet = selection.length > 280 ? selection.slice(0, 279) + "…" : selection;
      port.postMessage({
        selection: snippet.toWellFormed(),
        title: document.title.slice(0, 300).toWellFormed(),
      });
    }

    document.addEventListener("selectionchange", update);
    port.onDisconnect.addListener(() => document.removeEventListener("selectionchange", update));
    update();
  });
}
