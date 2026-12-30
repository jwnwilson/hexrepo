import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { activate } from "../extension.js";
import { agentSays, fakeHost, openPage, settle, status, userSays, withReplies } from "./helpers.js";

let page;
let host;
let stop;

const buttons = (root = page.chatBox) => [...root.querySelectorAll("button")];
const texts = (root) => buttons(root).map((button) => button.textContent);

function start(path) {
  page = openPage(path);
  stop = activate(host);
}

function offer(id, ...list) {
  host.emit(id, withReplies(...list));
  host.emit(id, status("idle"));
}

beforeEach(() => {
  host = fakeHost();
  start("/conversations/c1");
});
afterEach(() => {
  stop?.();
  mock.restoreAll();
});

test("shows replies when the agent is waiting", () => {
  offer("c1", "A", "B");

  assert.deepEqual(texts(), ["A", "B"]);
  assert.equal(page.chatBox.firstElementChild.dataset.chatExtras, "replies");
});

test("hides them while the agent works and after a user message", () => {
  offer("c1", "A");
  host.emit("c1", status("running"));
  assert.deepEqual(texts(), []);

  host.emit("c1", userSays("Something else"));
  host.emit("c1", status("idle"));
  assert.deepEqual(texts(), []);
});

test("replaces old replies with the newest message's", () => {
  offer("c1", "A");
  host.emit("c1", agentSays("No suggestions here"));

  assert.deepEqual(texts(), []);
});

test("shows text, never HTML", () => {
  offer("c1", "<img src=x>");

  assert.deepEqual(texts(), ["<img src=x>"]);
  assert.equal(page.chatBox.querySelector("img"), null);
});

test("sends once on a double click", async () => {
  let finish;
  host.send = () => new Promise((resolve) => (finish = resolve));
  offer("c1", "A", "B");

  const [first, second] = buttons();
  first.click();
  first.click();
  second.click();
  buttons().forEach((button) => button.click());
  assert.ok(buttons().every((button) => button.disabled));
  finish();
  await settle();

  assert.deepEqual(host.sent, [["c1", "A"]]);
  assert.deepEqual(texts(), []);
});

test("offers them again when sending fails", async () => {
  mock.method(console, "error", () => {});
  host.send = () => Promise.reject(new Error("offline"));
  offer("c1", "A", "B");

  buttons()[0].click();
  await settle();

  assert.equal(page.chatBox.querySelector('[role="alert"]').textContent, "Couldn't send. Try again.");
  assert.deepEqual(texts(), ["A", "B"]);
  assert.ok(buttons().every((button) => !button.disabled));
  assert.equal(console.error.mock.callCount(), 1);
});

test("forgets the previous conversation", async () => {
  mock.method(console, "error", () => {});
  let fail;
  host.send = () => new Promise((_, reject) => (fail = reject));
  offer("c1", "A");
  buttons()[0].click();

  page.goTo("/conversations/c2");
  await settle();
  fail(new Error("offline"));
  await settle();

  assert.deepEqual(host.stopped, ["c1"]);
  assert.deepEqual(texts(), []);
  assert.equal(page.chatBox.querySelector('[role="alert"]'), null);
  offer("c2", "B");
  assert.deepEqual(texts(), ["B"]);
});

test("puts the buttons back when the page redraws", async () => {
  offer("c1", "A");

  page.chatBox.querySelector("[data-chat-extras]").remove();
  await settle();

  assert.equal(page.chatBox.querySelectorAll("[data-chat-extras]").length, 1);
  assert.deepEqual(texts(), ["A"]);
});

test("does not redraw when nothing changed", async () => {
  offer("c1", "A");
  const [before] = buttons();

  page.addMessage("user", "typing");
  await settle();

  assert.equal(buttons()[0], before);
});

test("keeps the tab when there is no message box", () => {
  page.chatBox.remove();
  offer("c1", "A");

  const { container, close } = host.openPanel("c1");

  assert.equal(host.panels[0].id, "replies");
  assert.equal(host.panels[0].title, "Replies");
  assert.deepEqual(texts(container), ["A"]);
  host.emit("c1", status("running"));
  assert.match(container.textContent, /No suggested replies\./);
  close();
  offer("c1", "B");
  assert.deepEqual(texts(container), []);
});

test("works without App features it needs", () => {
  stop();
  mock.method(console, "error", () => {});
  delete host.registerConversationPanel;
  delete host.conversation;

  assert.doesNotThrow(() => (stop = activate(host)));
});

test("survives a conversation that cannot be followed", () => {
  stop();
  mock.method(console, "error", () => {});
  host.conversation.watch = () => {
    throw new Error("no longer active");
  };

  assert.doesNotThrow(() => (stop = activate(host)));
});

test("needs host API 1", () => {
  assert.throws(() => activate({ ...host, apiVersion: "2" }), /chat-extras needs host API 1/);
});

test("cleans up", async () => {
  offer("c1", "A");

  stop();
  page.addMessage("agent", "later");
  await settle();

  assert.equal(document.querySelector("[data-chat-extras]"), null);
  assert.deepEqual(host.stopped, ["c1"]);
  assert.equal(host.panels.length, 0);
});

test("keeps new replies that arrive before sending finishes", async () => {
  let finish;
  host.send = () => new Promise((resolve) => (finish = resolve));
  offer("c1", "A");
  buttons()[0].click();

  offer("c1", "B");
  finish();
  await settle();

  assert.deepEqual(texts(), ["B"]);
});

test("offers nothing unless the agent is waiting", () => {
  offer("c1", "A");
  for (const value of ["starting", "running", "paused", "deleted", "error"]) {
    host.emit("c1", status(value));
    assert.deepEqual(texts(), [], value);
  }
});

test("shows another conversation's tab as empty", () => {
  offer("c1", "A");

  assert.deepEqual(texts(host.openPanel("c2").container), []);
});

test("forgets an old error when a new message arrives", async () => {
  mock.method(console, "error", () => {});
  host.send = () => Promise.reject(new Error("offline"));
  offer("c1", "A");
  buttons()[0].click();
  await settle();

  offer("c1", "B");

  assert.deepEqual(texts(), ["B"]);
  assert.equal(page.chatBox.querySelector('[role="alert"]'), null);
});
