// Injected on demand into the top frame. Runs SingleFile on the live page.
import { getPageData } from "single-file-core/single-file.js";

const OPTIONS = {
  removeHiddenElements: false,
  removeUnusedStyles: true,
  removeUnusedFonts: true,
  removeAlternativeFonts: true,
  removeAlternativeMedias: true,
  removeAlternativeImages: true,
  groupDuplicateImages: true,
  compressHTML: true,
  removeFrames: true,
  blockScripts: true,
  blockVideos: true,
  blockAudios: true,
  // Scrolls and resizes the live page to trigger lazy images: too visible for
  // something that runs by itself.
  loadDeferredContent: false,
  maxResourceSizeEnabled: true,
  maxResourceSize: 5, // MB
  networkTimeout: 10000,
  saveFavicon: false,
  insertMetaCSP: false, // the viewer's own CSP applies
};

const isShown = (element) => element.getClientRects().length > 0;

function looksSensitive() {
  return [...document.querySelectorAll('input[type="password"], input[autocomplete*="cc-"]')].some(isShown);
}

// Fetches run here and never in the background page: only from here do they
// use the tab's own container, cookies and proxy.
globalThis.slonCapture = async ({ manual, maxBytes }) => {
  const url = location.href;
  const status = performance.getEntriesByType("navigation")[0]?.responseStatus ?? 0;
  if (document.contentType !== "text/html") return { skipped: "not an HTML page" };
  if (status >= 400) return { skipped: `the server answered ${status}` };
  if (!manual && looksSensitive()) return { skipped: "password or card form" };

  const { content } = await getPageData({ ...OPTIONS, url });
  if (location.href !== url) return { skipped: "the page changed while saving" };
  if (new Blob([content]).size > maxBytes) return { skipped: "too large" };
  return { url, title: document.title || url, html: content };
};
