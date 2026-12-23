import { LIMITS, formatBytes, isExcluded, parseWebUrl } from "./policy.js";

const $ = (id) => document.getElementById(id);
const send = (type, args = {}) => browser.runtime.sendMessage({ type, ...args });

const [tab] = await browser.tabs.query({ active: true, currentWindow: true });
const host = parseWebUrl(tab?.url)?.hostname;

async function render() {
  const { autoSave, excludedHosts, copies } = await send("state");
  $("auto").checked = autoSave;
  $("site").hidden = !host;
  if (host) {
    const excluded = isExcluded(tab.url, excludedHosts);
    // A site covered by a wider entry is allowed again by removing that entry.
    const entry = excludedHosts.find((candidate) => isExcluded(tab.url, [candidate]));
    $("save").disabled = excluded;
    $("exclude").textContent = excluded ? `Allow saving ${entry}` : `Never save ${host}`;
    $("exclude").onclick = () => run(() => (excluded ? send("include", { host: entry }) : send("exclude", { host })));
  }
  const used = copies.reduce((sum, { bytes }) => sum + bytes, 0);
  $("usage").textContent = `Saved pages: ${copies.length}, using ${formatBytes(used)} of ${formatBytes(LIMITS.totalBytes)}`;
}

async function run(action) {
  $("message").textContent = "";
  try {
    const result = await action();
    if (result?.saved) $("message").textContent = "Saved.";
    if (result?.skipped) $("message").textContent = `Not saved: ${result.skipped}.`;
  } catch (error) {
    $("message").textContent = `Failed: ${error.message}`;
  }
  await render();
}

$("auto").onchange = ({ target }) => run(() => send("setAutoSave", { value: target.checked }));
$("save").onclick = () => {
  $("save").disabled = true;
  run(() => send("save", { tabId: tab.id }));
};
$("manage").onclick = async () => {
  await browser.tabs.create({ url: browser.runtime.getURL("options.html") });
  window.close();
};

await render();
