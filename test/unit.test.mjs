import assert from "node:assert/strict";
import { test } from "node:test";
import { copyKey, formatBytes, groupBySite, isExcluded, isNetworkError, lookupKeys, selectEvictions } from "../src/policy.js";

test("only network failures may show a copy", () => {
  assert.ok(isNetworkError(`Error code ${0x804b0010}`)); // offline
  assert.ok(isNetworkError(`Error code ${0x804b001e}`)); // DNS
  assert.ok(isNetworkError(`Error code ${0x804b000d | 0}`)); // signed form
  assert.ok(!isNetworkError(`Error code ${0x805a1ff3}`)); // unknown issuer
  assert.ok(!isNetworkError(`Error code ${0x805d001f}`)); // phishing
  assert.ok(!isNetworkError(`Error code ${0x804b0002}`)); // aborted
  assert.ok(!isNetworkError(undefined));
  assert.ok(!isNetworkError("2152398864"));
});

test("keys ignore the fragment and keep cookie stores apart", () => {
  assert.equal(copyKey("a", "https://x.test/p?q=1#top"), copyKey("a", "https://x.test/p?q=1"));
  assert.notEqual(copyKey("a", "https://x.test/"), copyKey("b", "https://x.test/"));
  assert.equal(copyKey("a", "about:blank"), null);
});

test("http falls back to https, never the reverse", () => {
  assert.deepEqual(lookupKeys("a", "http://x.test/"), ["a|http://x.test/", "a|https://x.test/"]);
  assert.deepEqual(lookupKeys("a", "https://x.test/"), ["a|https://x.test/"]);
});

test("exclusions cover subdomains but not lookalikes", () => {
  assert.ok(isExcluded("https://bank.test/", ["bank.test"]));
  assert.ok(isExcluded("https://my.bank.test/", ["bank.test"]));
  assert.ok(!isExcluded("https://notbank.test/", ["bank.test"]));
});

test("eviction drops expired copies, then the oldest", () => {
  const copies = [
    { key: "expired", savedAt: 0, bytes: 1 },
    { key: "old", savedAt: 60, bytes: 60 },
    { key: "new", savedAt: 90, bytes: 60 },
  ];
  assert.deepEqual(selectEvictions(copies, 100, { maxAgeMs: 50, totalBytes: 100 }).sort(), ["expired", "old"]);
  assert.deepEqual(selectEvictions(copies.slice(1), 100, { maxAgeMs: 50, totalBytes: 200 }), []);
});

test("copies are grouped by site, largest first", () => {
  const copy = (url, savedAt, bytes) => ({ url, savedAt, bytes });
  const sites = groupBySite([copy("https://a.test/1", 1, 10), copy("https://b.test/", 2, 50), copy("https://a.test/2", 3, 20)]);
  assert.deepEqual(sites.map(({ host, bytes }) => [host, bytes]), [["b.test", 50], ["a.test", 30]]);
  assert.deepEqual(sites[1].copies.map(({ url }) => url), ["https://a.test/2", "https://a.test/1"]);
});

test("sizes are readable", () => {
  assert.equal(formatBytes(0), "0 MB");
  assert.equal(formatBytes(2000), "under 0.1 MB");
  assert.equal(formatBytes(3.6 * 1024 * 1024), "3.6 MB");
  assert.equal(formatBytes(1024 * 1024 * 1024), "1024 MB");
});
