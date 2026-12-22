const key = new URLSearchParams(location.search).get("key");
const status = document.getElementById("status");
const detail = document.getElementById("detail");
const retry = document.getElementById("retry");

/** Defence in depth: the sandbox and this page's CSP already stop scripts and requests. */
function prepare(html) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll('script, base, iframe, object, embed, meta[http-equiv]').forEach((element) => element.remove());
  const base = doc.createElement("base");
  base.target = "_top"; // links leave the copy and load in the tab
  doc.head.prepend(base);
  for (const link of doc.querySelectorAll("a[href], area[href]")) {
    const href = link.getAttribute("href");
    if (href.startsWith("#")) {
      link.setAttribute("href", `about:srcdoc${href}`);
      link.target = "_self";
    } else {
      link.removeAttribute("target");
    }
  }
  return `<!DOCTYPE html>${doc.documentElement.outerHTML}`;
}

function showConnection() {
  status.textContent = navigator.onLine ? "Saved copy" : "Offline copy";
}

const copy = await browser.runtime.sendMessage({ type: "copy", key });
if (copy) {
  document.title = `📴 ${copy.title}`;
  detail.textContent = `${new URL(copy.url).host}, saved ${new Date(copy.savedAt).toLocaleString()}`;
  retry.addEventListener("click", () => location.replace(copy.url));
  document.getElementById("page").srcdoc = prepare(copy.html);
  showConnection();
  addEventListener("online", showConnection);
  addEventListener("offline", showConnection);
} else {
  status.textContent = "This copy is no longer saved";
  retry.hidden = true;
}
