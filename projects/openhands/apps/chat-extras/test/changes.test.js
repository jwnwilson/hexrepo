import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { activate } from "../extension.js";
import { fakeHost, openPage, settle, status } from "./helpers.js";

const numbered = Array.from({ length: 30 }, (_, i) => `line ${i + 1}`);

let page;
let host;
let stop;
let files;
let tab;

/** Answers like OpenHands' git API, from `files`. */
function answer(path) {
  const url = new URL(path, "https://openhands.test");
  const asked = url.searchParams.get("path");
  if (url.pathname === "/api/git/changes") {
    return Object.entries(files).map(([name, { status: kind = "UPDATED" }]) => ({ status: kind, path: name }));
  }
  if (url.pathname !== "/api/git/diff") return undefined;
  const file = files[asked.replace("/work/repo/", "")];
  if (file.error) throw file.error;
  return { original: file.before, modified: file.after };
}

const rows = () => [...tab.container.querySelectorAll('[data-chat-extras="file"]')];
const toggle = (index) => rows()[index].querySelector("button");
const code = (index) => rows()[index].querySelector('[data-part="code"]');
const heading = () => tab.container.querySelector("header").textContent;
const asked = (part) => host.requests.filter((request) => request.includes(part));

async function openTab(id = "c1") {
  tab = host.openPanel(id, "changes");
  await settle();
}

beforeEach(() => {
  files = {
    "README.md": { before: "a\nb", after: "a\nB\nc" },
    "src/new é.py": { status: "ADDED", before: "", after: "<b>x</b>" },
  };
  host = fakeHost();
  host.request = async (path) => answer(path);
  page = openPage("/conversations/c1");
  stop = activate(host);
});
afterEach(() => {
  stop();
  mock.restoreAll();
});

test("lists files with their added and removed lines, all closed", async () => {
  await openTab();

  assert.deepEqual(rows().map((row) => row.querySelector("button").textContent), [
    "README.md+2−1",
    "src/new é.py+1−0",
  ]);
  assert.match(heading(), /2 files changed/);
  assert.match(heading(), /\+3−1/);
  assert.equal(toggle(0).getAttribute("aria-expanded"), "false");
  assert.equal(code(0).hidden, true);
  assert.equal(asked("/api/git/diff?path=%2Fwork%2Frepo%2Fsrc%2Fnew%20%C3%A9.py").length, 1);
});

test("opens and closes a file, showing text and never HTML", async () => {
  await openTab();

  toggle(1).click();
  assert.equal(toggle(1).getAttribute("aria-expanded"), "true");
  assert.equal(code(1).hidden, false);
  assert.match(code(1).textContent, /<b>x<\/b>/);
  assert.equal(code(1).querySelector("b"), null);
  assert.equal(code(0).hidden, true);

  toggle(1).click();
  assert.equal(code(1).hidden, true);
});

test("folds long unchanged parts until asked", async () => {
  files = { a: { before: numbered.join("\n"), after: numbered.with(14, "changed").join("\n") } };
  await openTab();
  toggle(0).click();
  const [fold] = code(0).querySelectorAll("button");
  assert.equal(fold.textContent, "11 unchanged lines");
  assert.doesNotMatch(code(0).textContent, /line 11line/);
  assert.equal(code(0).querySelectorAll('[data-kind="same"]').length, 6);

  fold.click();

  assert.equal(code(0).querySelectorAll('[data-kind="same"]').length, 17);
});

test("shows a very long file in parts", async () => {
  files = { a: { status: "ADDED", before: "", after: "x\n".repeat(2499) + "x" } };
  await openTab();
  toggle(0).click();
  assert.equal(code(0).querySelectorAll("[data-kind]").length, 1000);

  code(0).querySelector("button").click();
  assert.equal(code(0).querySelectorAll("[data-kind]").length, 2000);
  assert.equal(code(0).querySelector("button").textContent, "500 more lines");
});

test("lists files it cannot compare, without counts", async () => {
  mock.method(console, "error", () => {});
  files = {
    "big.log": { error: new Error("too large") },
    "new.png": { status: "ADDED", before: "", after: "" },
    "same.sh": { before: "a", after: "a" },
    "ok.txt": { before: "a", after: "b" },
  };
  await openTab();

  assert.deepEqual(rows().map((row) => row.querySelector("button").textContent), [
    "big.log",
    "new.png",
    "same.sh",
    "ok.txt+1−1",
  ]);
  assert.match(heading(), /4 files changed\+1−1/);
  for (const index of [0, 1, 2]) toggle(index).click();
  assert.match(code(0).textContent, /can't be shown/);
  assert.match(code(1).textContent, /empty, or not text/);
  assert.match(code(2).textContent, /No lines changed/);
});

test("does not show files that are not text", async () => {
  // OpenHands reads the old version loosely, and gives up on the new one
  files = {
    "logo.bin": { before: "\u0000\u0001\nx", after: "" },
    "latin.txt": { before: "caf\uFFFD\nx", after: "" },
    "about.md": { before: "a", after: "\uFFFD means unreadable" },
  };
  await openTab();

  assert.deepEqual(rows().map((row) => row.querySelector("button").textContent), [
    "logo.bin",
    "latin.txt",
    "about.md+1−1",
  ]);
  toggle(0).click();
  assert.match(code(0).textContent, /not text/);
});

test("says so when nothing changed", async () => {
  files = {};
  await openTab();

  assert.match(tab.container.textContent, /No changes yet/);
});

test("reads again when the agent finishes, keeping open files open", async () => {
  await openTab();
  toggle(0).click();
  const before = rows()[0];
  files = { "README.md": { before: "a\nb", after: "new" }, "z.txt": { status: "ADDED", before: "", after: "z" } };

  host.emit("c1", status("running"));
  await settle();
  assert.equal(rows().length, 2);
  assert.match(toggle(0).textContent, /\+2−1/);
  host.emit("c1", status("idle"));
  await settle();

  assert.deepEqual(rows().map((row) => row.querySelector("button").textContent), ["README.md+1−2", "z.txt+1−0"]);
  assert.equal(rows()[0], before);
  assert.equal(code(0).hidden, false);
  assert.match(code(0).textContent, /new/);
});

test("leaves an open file as it is when it did not change", async () => {
  files = { a: { before: numbered.join("\n"), after: numbered.with(14, "changed").join("\n") } };
  await openTab();
  toggle(0).click();
  code(0).querySelector("button").click();

  tab.container.querySelector("header button").click();
  await settle();

  assert.equal(code(0).querySelectorAll('[data-kind="same"]').length, 17);
});

test("reads once more when the agent finishes during a read", async () => {
  await openTab();
  host.emit("c1", status("idle"));
  host.emit("c1", status("running"));
  host.emit("c1", status("idle"));
  await settle();

  assert.equal(asked("/api/git/changes").length, 3);
});

test("says when the changes cannot be read, and recovers", async () => {
  mock.method(console, "error", () => {});
  host.request = () => Promise.reject(new Error("offline"));
  await openTab();
  assert.match(tab.container.querySelector('[role="alert"]').textContent, /Couldn't read the changes/);

  host.request = async (path) => answer(path);
  tab.container.querySelector("header button").click();
  await settle();

  assert.equal(tab.container.querySelector('[role="alert"]'), null);
  assert.equal(rows().length, 2);
});

test("counts only the first 200 files, and the rest when opened", async () => {
  files = Object.fromEntries(
    Array.from({ length: 202 }, (_, i) => [`f${i}`, { before: "", after: "x", status: "ADDED" }]),
  );
  await openTab();
  await settle();
  assert.equal(asked("/api/git/diff").length, 200);
  assert.equal(tab.container.querySelector("header").textContent.includes("+200"), false);

  toggle(201).click();
  await settle();

  assert.match(toggle(201).textContent, /\+1−0/);
  assert.match(code(201).textContent, /x/);
});

/** Holds back answers about files, to be sent in any order. */
function holdDiffs() {
  const held = [];
  host.request = async (path) => {
    if (!path.startsWith("/api/git/diff")) return answer(path);
    return new Promise((resolve) => held.push({ path, reply: () => resolve(answer(path)) }));
  };
  return held;
}

test("keeps the newest answer when an older one arrives late", async () => {
  files = { a: { before: "", after: "old", status: "ADDED" } };
  const held = holdDiffs();
  await openTab();
  toggle(0).click();
  await settle();
  assert.equal(held.length, 2);
  files = { a: { before: "", after: "new\nnew", status: "ADDED" } };

  held[1].reply();
  await settle();
  files = { a: { before: "", after: "old", status: "ADDED" } };
  held[0].reply();
  await settle();

  assert.equal(toggle(0).textContent, "a+2−0");
  assert.match(code(0).textContent, /new/);
});

test("reads a file again on refresh while its first read is still going", async () => {
  files = Object.fromEntries(
    Array.from({ length: 201 }, (_, i) => [`f${i}`, { before: "", after: "x", status: "ADDED" }]),
  );
  await openTab();
  await settle();
  const held = holdDiffs();
  toggle(200).click();
  host.request = async (path) => answer(path);
  files.f200 = { before: "", after: "x\ny", status: "ADDED" };

  tab.container.querySelector("header button").click();
  await settle();
  files.f200 = { before: "", after: "x", status: "ADDED" };
  held[0].reply();
  await settle();

  assert.equal(toggle(200).textContent, "f200+2−0");
});

test("stops when the tab closes", async () => {
  await openTab();
  tab.close();
  host.emit("c1", status("running"));
  host.emit("c1", status("idle"));
  await settle();

  assert.equal(asked("/api/git/changes").length, 1);
  assert.equal(tab.container.childElementCount, 0);
});

test("ignores other conversations", async () => {
  await openTab("c2");
  host.emit("c1", status("running"));
  host.emit("c1", status("idle"));
  await settle();

  assert.equal(asked("/api/git/changes").length, 1);
});
