import { isExcluded, parseWebUrl } from "./policy.js";

const $ = (id) => document.getElementById(id);
const send = (type, args = {}) => browser.runtime.sendMessage({ type, ...args });
const megabytes = (bytes) => `${(bytes / 1024 / 1024).toFixed(1)} MB`;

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
  const total = copies.reduce((sum, { bytes }) => sum + bytes, 0);
  $("summary").textContent = `${copies.length} saved, ${megabytes(total)}`;
  $("clear").hidden = copies.length === 0;
  $("copies").replaceChildren(...copies.sort((a, b) => b.savedAt - a.savedAt).map(row));
}

function row(copy) {
  const open = document.createElement("button");
  open.className = "copy";
  open.textContent = copy.title;
  const info = document.createElement("small");
  info.textContent = `${new URL(copy.url).host}, ${new Date(copy.savedAt).toLocaleString()}, ${megabytes(copy.bytes)}`;
  open.append(info);
  open.onclick = () => send("open", { key: copy.key }).then(() => window.close());
  const remove = document.createElement("button");
  remove.textContent = "✕";
  remove.setAttribute("aria-label", `Delete ${copy.title}`);
  remove.onclick = () => run(() => send("remove", { keys: [copy.key] }));
  const item = document.createElement("li");
  item.append(open, remove);
  return item;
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
$("clear").onclick = async () => {
  if ($("clear").dataset.armed) {
    delete $("clear").dataset.armed;
    $("clear").textContent = "Delete all copies";
    const { copies } = await send("state");
    run(() => send("remove", { keys: copies.map(({ key }) => key) }));
  } else {
    $("clear").dataset.armed = "1";
    $("clear").textContent = "Tap again to delete all copies";
  }
};

await render();
