// Saved copies. Metadata and page contents live apart so that listing copies
// never reads the pages themselves.
import { selectEvictions } from "./policy.js";

let opening;

function open() {
  opening ??= new Promise((resolve, reject) => {
    const request = indexedDB.open("slon", 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("meta", { keyPath: "key" });
      request.result.createObjectStore("content");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => {
      opening = undefined;
      reject(request.error);
    };
  });
  return opening;
}

/** Runs `work` in one transaction and resolves, once it is committed, with its request's result. */
async function transact(mode, work) {
  const db = await open();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(["meta", "content"], mode);
    const request = work(tx.objectStore("meta"), tx.objectStore("content"));
    tx.oncomplete = () => resolve(request?.result);
    tx.onabort = () => reject(tx.error);
  });
}

export const list = () => transact("readonly", (meta) => meta.getAll());
export const getMeta = (key) => transact("readonly", (meta) => meta.get(key));

export async function getContent(key) {
  const blob = await transact("readonly", (_, content) => content.get(key));
  return blob?.text();
}

export async function put(copy, html) {
  const blob = new Blob([html], { type: "text/html" });
  await transact("readwrite", (meta, content) => {
    meta.put({ ...copy, bytes: blob.size });
    content.put(blob, copy.key);
  });
  await remove(selectEvictions(await list(), Date.now()));
}

export async function remove(keys) {
  if (keys.length === 0) return;
  await transact("readwrite", (meta, content) => {
    for (const key of keys) {
      meta.delete(key);
      content.delete(key);
    }
  });
}

export const clear = () =>
  transact("readwrite", (meta, content) => {
    meta.clear();
    content.clear();
  });
