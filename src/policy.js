// Pure decisions, free of browser APIs so they can be unit tested.

const MB = 1024 * 1024;
export const LIMITS = {
  pageBytes: 15 * MB,
  totalBytes: 1024 * MB,
  maxAgeMs: 30 * 24 * 60 * 60 * 1000,
  recaptureMs: 2 * 60 * 1000,
};

// Only "the network is not there" errors. Everything else, above all TLS and
// Safe Browsing errors, must keep showing the browser's own page: a saved copy
// there would hide a security warning. Unknown codes are therefore refused.
const NETWORK_ERRORS = new Set([
  0x804b000d, // NS_ERROR_CONNECTION_REFUSED
  0x804b000e, // NS_ERROR_NET_TIMEOUT
  0x804b0010, // NS_ERROR_OFFLINE
  0x804b0014, // NS_ERROR_NET_RESET
  0x804b001e, // NS_ERROR_UNKNOWN_HOST
  0x804b002a, // NS_ERROR_UNKNOWN_PROXY_HOST
  0x804b0046, // NS_ERROR_DOCUMENT_NOT_CACHED
  0x804b0047, // NS_ERROR_NET_INTERRUPT
  0x804b0048, // NS_ERROR_PROXY_CONNECTION_REFUSED
]);

/** `error` is webNavigation's "Error code 2152398864". */
export function isNetworkError(error) {
  const match = /^Error code (-?\d+)$/.exec(error || "");
  return match !== null && NETWORK_ERRORS.has(Number(match[1]) >>> 0);
}

export function parseWebUrl(url) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed : null;
  } catch {
    return null;
  }
}

export function copyKey(cookieStoreId, url) {
  const parsed = parseWebUrl(url);
  if (!parsed) return null;
  parsed.hash = "";
  return `${cookieStoreId}|${parsed.href}`;
}

/** Keys worth trying for a failed load. An http link may have been saved as https, never the reverse. */
export function lookupKeys(cookieStoreId, url) {
  const parsed = parseWebUrl(url);
  if (!parsed) return [];
  const keys = [copyKey(cookieStoreId, url)];
  if (parsed.protocol === "http:") {
    parsed.protocol = "https:";
    keys.push(copyKey(cookieStoreId, parsed.href));
  }
  return keys;
}

export function isExcluded(url, excludedHosts) {
  const host = parseWebUrl(url)?.hostname;
  if (!host) return true;
  return excludedHosts.some((excluded) => host === excluded || host.endsWith(`.${excluded}`));
}

/** Keys to delete: everything expired, then the oldest until the rest fits. */
export function selectEvictions(copies, now, limits = LIMITS) {
  const evict = [];
  let total = 0;
  for (const copy of [...copies].sort((a, b) => b.savedAt - a.savedAt)) {
    if (now - copy.savedAt > limits.maxAgeMs || total + copy.bytes > limits.totalBytes) {
      evict.push(copy.key);
    } else {
      total += copy.bytes;
    }
  }
  return evict;
}

/** Copies grouped by site: the largest site first, each with its newest copy first. */
export function groupBySite(copies) {
  const sites = new Map();
  for (const copy of [...copies].sort((a, b) => b.savedAt - a.savedAt)) {
    const host = parseWebUrl(copy.url).hostname;
    if (!sites.has(host)) sites.set(host, { host, bytes: 0, copies: [] });
    const site = sites.get(host);
    site.bytes += copy.bytes;
    site.copies.push(copy);
  }
  return [...sites.values()].sort((a, b) => b.bytes - a.bytes);
}

export function formatBytes(bytes) {
  if (bytes === 0) return "0 MB";
  const megabytes = bytes / MB;
  return megabytes < 0.1 ? "under 0.1 MB" : `${megabytes.toFixed(megabytes < 100 ? 1 : 0)} MB`;
}
