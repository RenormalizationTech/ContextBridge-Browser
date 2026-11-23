chrome.action.onClicked.addListener((tab) => {
  chrome.sidePanel.open({ windowId: tab.windowId }).catch(console.error);
  chrome.runtime.sendMessage({ type: "page-access", windowId: tab.windowId }).catch(() => {
    // Opening a new panel may take longer than sending the message.
  });
});
