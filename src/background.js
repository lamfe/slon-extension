import * as store from "./store.js";
import { LIMITS, copyKey, isExcluded, isNetworkError, lookupKeys, parseWebUrl } from "./policy.js";

const VIEWER = browser.runtime.getURL("viewer.html");
const SETTLE_MS = 1500;
const CAPTURE_TIMEOUT_MS = 45000;

async function settings() {
  return browser.storage.local.get({ autoSave: true, excludedHosts: [] });
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// --- Saving ---------------------------------------------------------------

const pending = new Map(); // tabId -> timer
let queue = Promise.resolve(); // one capture at a time

function schedule(tabId) {
  cancel(tabId);
  pending.set(
    tabId,
    setTimeout(() => {
      pending.delete(tabId);
      capture(tabId).catch((error) => console.warn("Slon: not saved:", error));
    }, SETTLE_MS),
  );
}

function cancel(tabId) {
  clearTimeout(pending.get(tabId));
  pending.delete(tabId);
}

function capture(tabId, manual = false) {
  const result = queue.then(() => captureNow(tabId, manual));
  queue = result.catch(() => {});
  return result;
}

async function captureNow(tabId, manual) {
  const tab = await browser.tabs.get(tabId);
  const { autoSave, excludedHosts } = await settings();
  if (tab.incognito || !parseWebUrl(tab.url)) return { skipped: "this page cannot be saved" };
  if (isExcluded(tab.url, excludedHosts)) return { skipped: "this site is excluded" };
  // Offline, a page may come from the HTTP cache without its images; keep the better copy.
  if (!navigator.onLine) return { skipped: "you are offline" };
  if (!manual) {
    if (!autoSave) return { skipped: "automatic saving is off" };
    const existing = await store.getMeta(copyKey(tab.cookieStoreId, tab.url));
    if (existing && Date.now() - existing.savedAt < LIMITS.recaptureMs) return { skipped: "saved just now" };
  }

  const [loaded] = await browser.tabs.executeScript(tabId, { code: "typeof slonCapture === 'function'" });
  if (!loaded) await browser.tabs.executeScript(tabId, { file: "capture.js" });
  const args = JSON.stringify({ manual, maxBytes: LIMITS.pageBytes });
  const [page] = await Promise.race([
    browser.tabs.executeScript(tabId, { code: `slonCapture(${args})` }),
    wait(CAPTURE_TIMEOUT_MS).then(() => [{ skipped: "saving took too long" }]),
  ]);
  if (page.skipped) return page;

  // Settings may have changed, and the tab may have moved on, while saving.
  const current = await settings();
  if (isExcluded(page.url, current.excludedHosts)) return { skipped: "this site is excluded" };
  if (!manual && !current.autoSave) return { skipped: "automatic saving is off" };

  const key = copyKey(tab.cookieStoreId, page.url);
  await store.put({ key, url: page.url, title: page.title, savedAt: Date.now() }, page.html);
  return { saved: true };
}

// --- Showing --------------------------------------------------------------

async function findCopy(cookieStoreId, url) {
  for (const key of lookupKeys(cookieStoreId, url)) {
    const copy = await store.getMeta(key);
    if (copy && Date.now() - copy.savedAt <= LIMITS.maxAgeMs) return copy;
  }
  return undefined;
}

// tabId -> number of navigations started. Comparing addresses instead would not
// do: right after a failure a tab may still report the page before it.
const navigations = new Map();

async function showCopy(tabId, failedUrl) {
  const navigation = navigations.get(tabId);
  const tab = await browser.tabs.get(tabId);
  if (tab.incognito) return;
  const copy = await findCopy(tab.cookieStoreId, failedUrl);
  if (!copy) return;
  // The user may have navigated away during the lookup.
  if (navigations.get(tabId) !== navigation) return;
  await browser.tabs.update(tabId, { url: `${VIEWER}?key=${encodeURIComponent(copy.key)}` });
}

/**
 * Finds tabs that failed before this script was listening, which is what
 * happens when the browser restores a tab right after being killed.
 *
 * A script cannot be injected into an error page, but that does not say which
 * error it is, and a certificate warning must never be covered. So this only
 * acts while the browser reports being offline, when no such error can occur.
 */
async function rescue(tabId) {
  if (navigator.onLine) return;
  const tab = await browser.tabs.get(tabId);
  if (tab.incognito || tab.discarded || tab.status !== "complete" || !parseWebUrl(tab.url)) return;
  try {
    await browser.tabs.executeScript(tabId, { code: "1", runAt: "document_start" });
  } catch {
    await showCopy(tabId, tab.url);
  }
}

async function rescueAll() {
  const tabs = await browser.tabs.query({});
  await Promise.allSettled(tabs.map((tab) => rescue(tab.id)));
}

// --- Events ---------------------------------------------------------------

browser.webNavigation.onBeforeNavigate.addListener(({ tabId, frameId }) => {
  if (frameId !== 0) return;
  cancel(tabId);
  navigations.set(tabId, (navigations.get(tabId) ?? 0) + 1);
});
browser.webNavigation.onCompleted.addListener(({ tabId, frameId, url }) => {
  if (frameId === 0 && parseWebUrl(url)) schedule(tabId);
});
browser.webNavigation.onHistoryStateUpdated.addListener(({ tabId, frameId }) => {
  if (frameId === 0) schedule(tabId);
});
browser.webNavigation.onErrorOccurred.addListener(({ tabId, frameId, url, error }) => {
  if (frameId !== 0) return;
  cancel(tabId);
  if (isNetworkError(error)) showCopy(tabId, url).catch(console.warn);
});
browser.tabs.onRemoved.addListener((tabId) => {
  cancel(tabId);
  navigations.delete(tabId);
});
browser.tabs.onActivated.addListener(async ({ tabId }) => {
  await wait(1000);
  rescue(tabId).catch(() => {});
});

(async () => {
  for (const delay of [0, 1500, 4000]) {
    await wait(delay);
    await rescueAll();
  }
})();

// --- Messages from the popup and the viewer -------------------------------

async function addExclusion(host) {
  const { excludedHosts } = await settings();
  await browser.storage.local.set({ excludedHosts: [...new Set([...excludedHosts, host])] });
  const copies = await store.list();
  await store.remove(copies.filter(({ url }) => isExcluded(url, [host])).map(({ key }) => key));
}

const handlers = {
  state: async () => ({ ...(await settings()), copies: await store.list() }),
  save: ({ tabId }) => capture(tabId, true),
  setAutoSave: ({ value }) => browser.storage.local.set({ autoSave: value }),
  exclude: ({ host }) => addExclusion(host),
  include: async ({ host }) => {
    const { excludedHosts } = await settings();
    await browser.storage.local.set({ excludedHosts: excludedHosts.filter((entry) => entry !== host) });
  },
  remove: ({ keys }) => store.remove(keys),
  clear: () => store.clear(),
  open: ({ key }) => browser.tabs.create({ url: `${VIEWER}?key=${encodeURIComponent(key)}` }).then(() => {}),
  // Asked for by the viewer instead of read there: in a container tab the
  // viewer would see a different, empty database.
  copy: async ({ key }) => {
    const [meta, html] = await Promise.all([store.getMeta(key), store.getContent(key)]);
    return meta && html !== undefined ? { ...meta, html } : null;
  },
};

browser.runtime.onMessage.addListener((message, sender) => {
  if (!sender.url?.startsWith(browser.runtime.getURL("")) || !Object.hasOwn(handlers, message.type)) return undefined;
  return handlers[message.type](message);
});
