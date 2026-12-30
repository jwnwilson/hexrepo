import assert from "node:assert/strict";
import { test } from "node:test";

import { compareLines, foldUnchanged } from "../extension.js";

const text = (...lines) => lines.join("\n");
const numbered = (count) => Array.from({ length: count }, (_, i) => `line ${i + 1}`);
const short = (rows) => rows.map(({ kind, text: line }) => `${kind[0]} ${line}`);
const count = (rows, kind) => rows.filter((row) => row.kind === kind).length;

/** What each side says, put together again from the rows. */
const side = (rows, other) =>
  rows.filter(({ kind }) => kind !== other).map((row) => row.text).join("\n");

test("finds changed, added and removed lines", () => {
  const rows = compareLines(text("a", "b", "c"), text("a", "B", "c", "d"));

  assert.deepEqual(short(rows), ["s a", "r b", "a B", "s c", "a d"]);
});

test("numbers lines by the file they are in", () => {
  const rows = compareLines(text("a", "b", "c"), text("x", "a", "c"));

  assert.deepEqual(rows.map(({ kind, number }) => [kind, number]), [
    ["added", 1],
    ["same", 2],
    ["removed", 2],
    ["same", 3],
  ]);
});

test("treats empty text as no lines", () => {
  assert.deepEqual(short(compareLines("", text("a", "b"))), ["a a", "a b"]);
  assert.deepEqual(short(compareLines("a", "")), ["r a"]);
  assert.deepEqual(compareLines("", ""), []);
  assert.deepEqual(short(compareLines("a", "a")), ["s a"]);
});

test("finds the fewest changes, and loses nothing", () => {
  const before = text("a", "b", "c", "a", "b", "b", "a");
  const after = text("c", "b", "a", "b", "a", "c");
  const rows = compareLines(before, after);

  assert.equal(count(rows, "added") + count(rows, "removed"), 5);
  assert.equal(side(rows, "added"), before);
  assert.equal(side(rows, "removed"), after);
});

test("stays quick when two long files share nothing", () => {
  const before = numbered(20000).join("\n");
  const after = before.replaceAll("line", "row");
  const started = performance.now();
  const rows = compareLines(before, after);

  assert.equal(count(rows, "added"), 20000);
  assert.equal(count(rows, "removed"), 20000);
  assert.equal(side(rows, "removed"), after);
  assert.ok(performance.now() - started < 2000);
});

test("folds unchanged lines away from a change", () => {
  const before = numbered(20);
  const after = before.with(9, "changed");
  const parts = foldUnchanged(compareLines(before.join("\n"), after.join("\n")));

  assert.deepEqual(parts.map(({ isFolded, rows }) => [isFolded, rows.length]), [
    [true, 6],
    [false, 8],
    [true, 7],
  ]);
});

test("does not fold a single line", () => {
  const before = numbered(5);
  const parts = foldUnchanged(compareLines(before.join("\n"), before.with(4, "x").join("\n")));

  assert.deepEqual(parts.map(({ isFolded, rows }) => [isFolded, rows.length]), [[false, 6]]);
});

test("copes with a very long change", () => {
  const added = numbered(300000);
  // One unchanged line that is too far from the change, but not worth folding
  const rows = compareLines(numbered(4).join("\n"), [...numbered(4), ...added].join("\n"));
  const parts = foldUnchanged(rows);

  assert.deepEqual(parts.map((part) => part.rows.length), [300004]);
});
