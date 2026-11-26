/**
 * DevActive Analyzer Chrome Extension — Background service worker.
 *
 * Responsibilities:
 *  - Register the "Analyze with DevActive" context menu.
 *  - Capture selected code from a webpage and hand it to the side panel.
 *  - Persist the DevActive access token in chrome.storage.local (secure,
 *    extension-isolated storage; never logged, never sent to third parties).
 *  - Relay API base URL settings between background and side panel.
 */

const DEFAULT_API_BASE = "http://localhost:8000";
const STORAGE_KEYS = {
  TOKEN: "devactive_access_token",
  API_BASE: "devactive_api_base",
};

async function getStored(key, fallback) {
  const item = await chrome.storage.local.get(key);
  return item[key] !== undefined ? item[key] : fallback;
}

async function setStored(key, value) {
  await chrome.storage.local.set({ [key]: value });
}

async function removeStored(key) {
  await chrome.storage.local.remove(key);
}

/** Create the context menu on install/update. */
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "devactive-analyze-selection",
    title: "Analyze with DevActive",
    contexts: ["selection"],
  });
});

/**
 * When the user selects code and invokes the context menu, stash the
 * selected text and open the side panel so the user can analyze it.
 */
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "devactive-analyze-selection") return;
  if (!info.selectionText || !info.selectionText.trim()) return;

  await setStored("devactive_pending_code", info.selectionText.trim());

  // Open/focus the side panel for the current tab.
  try {
    await chrome.sidePanel.setOptions({ tabId: tab.id, path: "sidepanel.html" });
    await chrome.sidePanel.open({ windowId: tab.windowId });
  } catch (err) {
    // Side panel API may not be available in all contexts; the user can
    // still open the side panel from the toolbar action.
    console.debug("sidePanel.open unavailable", err);
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message.type === "getStored") {
    getStored(message.key, message.fallback).then(sendResponse);
    return true;
  }
  if (message.type === "setStored") {
    setStored(message.key, message.value).then(sendResponse);
    return true;
  }
  if (message.type === "removeStored") {
    removeStored(message.key).then(sendResponse);
    return true;
  }
  return false;
});
