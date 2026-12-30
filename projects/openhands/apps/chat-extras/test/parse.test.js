import assert from "node:assert/strict";
import { test } from "node:test";

import {
  conversationIdFrom,
  imageUrl,
  parseSuggestions,
  workspacePath,
} from "../extension.js";

const line = (list) => `Done.\n<!-- suggestions: ${JSON.stringify(list)} -->`;

test("reads one to three suggestions, trimmed", () => {
  assert.deepEqual(parseSuggestions(line([" Open a PR ", "Stop"])), ["Open a PR", "Stop"]);
  assert.deepEqual(parseSuggestions(line(["a"]) + "\n \n"), ["a"]);
  assert.deepEqual(parseSuggestions(line(["x".repeat(120)])), ["x".repeat(120)]);
});

test("ignores anything else", () => {
  const lists = [[], ["a", "b", "c", "d"], [""], [" "], ["x".repeat(121)], [1], { a: 1 }];
  for (const list of lists) assert.deepEqual(parseSuggestions(line(list)), []);
  const texts = ["", "Done.", "<!-- suggestions: [oops] -->", '<!-- suggestions: ["a"'];
  for (const text of texts) assert.deepEqual(parseSuggestions(text), []);
});

test("only a line at the very end counts", () => {
  assert.deepEqual(parseSuggestions(line(["a"]) + "\nMore text"), []);
  assert.deepEqual(parseSuggestions(line(["old"]) + "\n" + line(["new"])), ["new"]);
});

test("finds images inside the workspace", () => {
  const cases = {
    "a.png": "a.png",
    "./out/a.png": "out/a.png",
    "/work/repo/out/a.png": "out/a.png",
    "my%20chart%20%C3%A9.png": "my chart é.png",
    "out/../a.png": "a.png",
  };
  for (const [src, path] of Object.entries(cases)) {
    assert.equal(workspacePath(src, "/work/repo"), path);
    assert.equal(workspacePath(src, "/work/repo/"), path);
  }
});

test("leaves every other address alone", () => {
  const others = [
    "https://x.test/a.png",
    "//x.test/a.png",
    "data:image/png;base64,AA",
    "blob:x",
    "../a.png",
    "/etc/a.png",
    "/work/repository/a.png",
    "%2e%2e/a.png",
    "%zz.png",
    "/api/conversations/c1/workspace/a.png",
    "",
  ];
  for (const src of others) assert.equal(workspacePath(src, "/work/repo"), null, src);
});

test("builds OpenHands' own address", () => {
  assert.equal(
    imageUrl("c1", "out/my chart é#1.png"),
    "/api/conversations/c1/workspace/out/my%20chart%20%C3%A9%231.png",
  );
});

test("knows which conversation is open", () => {
  assert.equal(conversationIdFrom("/conversations/0a1b-2c"), "0a1b-2c");
  assert.equal(conversationIdFrom("/canvas/conversations/0a1b-2c/panel"), "0a1b-2c");
  for (const path of ["/", "/conversations", "/shared/conversations/0a1b", "/conversations/task-1"]) {
    assert.equal(conversationIdFrom(path), null, path);
  }
});
