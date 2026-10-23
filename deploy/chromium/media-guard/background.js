function isKioskHome(url) {
  try {
    const target = new URL(url);
    return ["127.0.0.1", "localhost", "[::1]"].includes(target.hostname)
      && target.protocol === "http:" && target.port === "8080" && target.pathname === "/";
  } catch {
    return false;
  }
}

async function cleanUpHome(details) {
  if (details.frameId !== 0 || !isKioskHome(details.url)) return;
  try {
    const current = await chrome.tabs.get(details.tabId);
    const tabs = await chrome.tabs.query({windowId: current.windowId});
    for (const tab of tabs) {
      if (tab.id === details.tabId) continue;
      await chrome.tabs.sendMessage(tab.id, {type: "stop-media"}).catch(() => {});
      await chrome.tabs.remove(tab.id).catch(() => {});
    }
  } catch {
    // The window may have closed while the navigation event was being handled.
  }
}

chrome.webNavigation.onCommitted.addListener(cleanUpHome);
chrome.webNavigation.onHistoryStateUpdated.addListener(cleanUpHome);
