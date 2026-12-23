import { LIMITS, formatBytes, groupBySite } from "./policy.js";

const $ = (id) => document.getElementById(id);
const send = (type, args = {}) => browser.runtime.sendMessage({ type, ...args });
const count = (copies) => `${copies.length} ${copies.length === 1 ? "page" : "pages"}`;

const expanded = new Set(); // hosts, kept open when the list is drawn again
let state;

async function refresh() {
  state = await send("state");
  $("auto").checked = state.autoSave;

  const used = state.copies.reduce((sum, { bytes }) => sum + bytes, 0);
  $("usage").textContent = `${formatBytes(used)} of ${formatBytes(LIMITS.totalBytes)} used by ${count(state.copies)}`;
  $("meter").max = LIMITS.totalBytes;
  $("meter").value = used;
  $("clear").disabled = state.copies.length === 0;

  $("excluded").hidden = state.excludedHosts.length === 0;
  $("hosts").replaceChildren(
    ...[...state.excludedHosts].sort().map((host) =>
      element("li", {}, element("span", { textContent: host }), button("Allow", `Allow saving ${host}`, () => send("include", { host }))),
    ),
  );
  drawSites();
}

function drawSites() {
  const query = $("filter").value.trim().toLowerCase();
  const matches = state.copies.filter(({ title, url }) => `${title} ${url}`.toLowerCase().includes(query));
  $("filter").hidden = state.copies.length === 0;
  $("empty").textContent = matches.length > 0 ? "" : query ? "No saved page matches." : "Nothing saved yet.";
  $("sites").replaceChildren(...groupBySite(matches).map((site) => drawSite(site, query !== "")));
}

function drawSite({ host, bytes, copies }, searching) {
  const summary = element(
    "summary",
    {},
    element("strong", { textContent: host }),
    element("small", { textContent: `${count(copies)}, ${formatBytes(bytes)}` }),
  );
  const details = element("details", { open: searching || expanded.has(host) }, summary);
  // Rows are drawn when first opened: there can be hundreds.
  const fill = () => {
    if (details.childElementCount > 1) return;
    const label = searching ? `Delete these ${count(copies)}` : `Delete all from ${host}`;
    const removeAll = element("button", { textContent: label });
    confirmTwice(removeAll, () => send("remove", { keys: copies.map(({ key }) => key) }));
    details.append(element("ul", {}, ...copies.map(drawCopy)), removeAll);
  };
  if (details.open) fill();
  details.addEventListener("toggle", () => {
    if (details.open) fill();
    if (!searching) expanded[details.open ? "add" : "delete"](host);
  });
  return details;
}

function drawCopy(copy) {
  const { pathname, search } = new URL(copy.url);
  const info = `${pathname}${search}\n${new Date(copy.savedAt).toLocaleString()}, ${formatBytes(copy.bytes)}`;
  const open = element("button", { className: "copy", textContent: copy.title }, element("small", { textContent: info }));
  open.onclick = () => send("open", { key: copy.key });
  return element("li", {}, open, button("✕", `Delete ${copy.title}`, () => send("remove", { keys: [copy.key] })));
}

function element(name, properties, ...children) {
  const created = Object.assign(document.createElement(name), properties);
  created.append(...children);
  return created;
}

function button(text, description, action) {
  const created = element("button", { textContent: text, onclick: () => run(action) });
  created.setAttribute("aria-label", description);
  return created;
}

/** Runs the action on a second tap within a few seconds. */
function confirmTwice(target, action) {
  const label = target.textContent;
  let timer;
  target.onclick = () => {
    const confirmed = target.classList.toggle("armed") === false;
    clearTimeout(timer);
    target.textContent = confirmed ? label : "Tap again to delete";
    if (confirmed) return run(action);
    timer = setTimeout(() => {
      target.classList.remove("armed");
      target.textContent = label;
    }, 4000);
  };
}

async function run(action) {
  $("message").textContent = "";
  try {
    await action();
  } catch (error) {
    $("message").textContent = `Failed: ${error.message}`;
  }
  await refresh();
}

const days = LIMITS.maxAgeMs / (24 * 60 * 60 * 1000);
$("limits").textContent = `Pages are deleted after ${days} days, or earlier, oldest first, when space runs out.`;
$("auto").onchange = ({ target }) => run(() => send("setAutoSave", { value: target.checked }));
$("filter").oninput = drawSites;
confirmTwice($("clear"), () => send("clear"));
// Pages may have been saved while this tab was in the background.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});

await refresh();
