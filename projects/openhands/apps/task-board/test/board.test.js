import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { activate } from "../extension.js";
import { DOWN, HOME, LIST, later, pass, settle, start } from "./helpers.js";

let world;
beforeEach(() => {
  world = start();
});
afterEach(() => world.stop());

const columns = () =>
  world.all("section").map((column) => [
    column.getAttribute("aria-label"),
    [...column.querySelectorAll("a")].map((card) => card.querySelector("span").textContent),
  ]);
const column = (name) => world.find(`section[aria-label="${name}"]`);

function drag(kind, target) {
  const event = new world.window.Event(kind, { bubbles: true, cancelable: true });
  event.dataTransfer = { setData() {} };
  target.dispatchEvent(event);
  return event;
}

test("draws the server's columns, with titles as text", async () => {
  await world.open();

  assert.deepEqual(columns(), [
    ["Needs you", ["Date format"]],
    ["In Progress", []],
    ["To Do", []],
    ["Backlog", ["<img src=x onerror=alert(1)>"]],
    ["Done", []],
  ]);
  assert.equal(world.find("main img"), null);
  assert.match(world.text(), /Service: on/);
  assert.match(column("Needs you").textContent, /Question/);
  const { signal, ...sentTo } = world.sentTo;
  assert.deepEqual(sentTo, { url: "/board-api/ask", method: "POST", type: "application/json" });
});

test("says when no task will start", async () => {
  world.answers.list = { ok: { ...LIST, isOn: false, notice: "Paused. No task will start." } };
  await world.open();

  assert.match(world.text(), /Paused\. No task will start\./);
  assert.doesNotMatch(world.text(), /Service: on/);
});

test("says when there are no tasks", async () => {
  world.answers.list = { ok: { ...LIST, columns: LIST.columns.map((each) => ({ ...each, cards: [] })) } };
  await world.open();

  assert.match(world.text(), /No tasks yet\. Add one in Notion\./);
});

test("asks for nothing after I leave", async () => {
  await world.open();
  world.leave();
  await pass(60_000);

  assert.equal(world.of("list").length, 1);
});

test("leaves nothing behind", async () => {
  const first = later();
  world.answers.list = first.promise;
  await world.open();
  world.leave();
  first.answer({ ok: LIST });
  await pass(60_000);
  world.hide(false);
  await settle();

  assert.equal(world.of("list").length, 1);
  assert.equal(world.text(), "");
  assert.equal(world.find("style"), null);
  world.stop();
  assert.equal(world.pages.size, 0);
});

test("refreshes every 15 seconds, one request at a time, but not while hidden", async () => {
  await world.open();
  await pass(15_000);
  assert.equal(world.of("list").length, 2);

  world.hide(true);
  await pass(60_000);
  assert.equal(world.of("list").length, 2);

  const slow = later();
  world.answers.list = slow.promise;
  world.hide(false);
  await pass(60_000);
  assert.equal(world.of("list").length, 3);
});

test("a refresh keeps the keyboard on the same card", async () => {
  await world.open();
  column("Backlog").querySelector("a").focus();
  world.answers.list = { ok: { ...LIST, isOn: false, notice: "Paused" } };
  await pass(15_000);

  assert.equal(world.window.document.activeElement, column("Backlog").querySelector("a"));
});

for (const [name, answer, expected] of [
  ["Notion", DOWN, /Notion can't be reached\. Try again\. Last updated/],
  ["the server", new Error("offline"), /The task board can't be reached\. Try again\. Last updated/],
  ["a broken server", new Response("<html>", { status: 502 }), /The task board can't be reached/],
]) {
  test(`keeps the tasks when ${name} can't be reached`, async () => {
    await world.open();
    world.answers.list = answer;
    await pass(15_000);

    assert.match(world.find('[role="alert"]').textContent, expected);
    assert.deepEqual(columns()[0], ["Needs you", ["Date format"]]);

    world.answers.list = { ok: LIST };
    await pass(15_000);
    assert.equal(world.find('[role="alert"]'), null);
  });
}

test("offers to sign in again in another tab, then carries on", async () => {
  await world.open();
  world.answers.list = new Response("{}", { status: 401 });
  await pass(15_000);

  const link = world.find('[role="alert"] a');
  assert.match(world.find('[role="alert"]').textContent, /You've been signed out\./);
  assert.equal(link.target, "_blank"); // Here it would lose what was typed

  world.answers.list = { ok: LIST };
  world.hide(false);
  await settle();
  assert.equal(world.find('[role="alert"]'), null);
});

test("opens a card without reloading, or in a new tab if asked", async () => {
  await world.open();
  const link = column("Needs you").querySelector("a");
  const click = (options) => {
    let stayed;
    const event = new world.window.MouseEvent("click", { bubbles: true, cancelable: true, ...options });
    const last = () => {
      stayed = event.defaultPrevented;
      event.preventDefault(); // jsdom can't follow links
    };
    link.parentElement.addEventListener("click", last, { once: true });
    link.dispatchEvent(event);
    return stayed;
  };
  assert.equal(click({ metaKey: true }), false);
  assert.deepEqual(world.visited, []);
  assert.equal(click({}), true);

  assert.equal(link.getAttribute("href"), `${HOME}/t1`);
  assert.deepEqual(world.visited, [`${HOME}/t1`]);
});

test("moves a dropped card at once, then shows what the server says", async () => {
  await world.open();
  const move = later();
  world.answers.move = move.promise;
  drag("dragstart", column("Needs you").querySelector("a"));
  assert.equal(drag("dragover", column("To Do")).defaultPrevented, true);
  drag("drop", column("To Do"));
  await settle();

  assert.deepEqual(world.of("move"), [{ do: "move", id: "t1", from: "Blocked", to: "To Do" }]);
  assert.deepEqual(columns()[2], ["To Do", ["Date format"]]);
  assert.deepEqual(columns()[0], ["Needs you", []]);

  move.answer(DOWN);
  await settle();
  assert.deepEqual(columns()[0], ["Needs you", ["Date format"]]);
  assert.match(world.find('[role="alert"]').textContent, /Notion can't be reached/);
});

test("a refresh from before a move doesn't put the card back", async () => {
  await world.open();
  const old = later();
  world.answers.list = old.promise;
  await pass(15_000);
  drag("dragstart", column("Needs you").querySelector("a"));
  drag("drop", column("Done"));
  await settle(); // The move is done, and the old list still on its way
  world.answers.list = later().promise;
  old.answer({ ok: LIST });
  await settle();

  assert.deepEqual(columns()[4], ["Done", ["Date format"]]);
});

test("a move that worked stays, even if the refresh after it fails", async () => {
  await world.open();
  world.answers.list = DOWN;
  drag("dragstart", column("Needs you").querySelector("a"));
  drag("drop", column("To Do"));
  await settle();

  assert.deepEqual(columns()[2], ["To Do", ["Date format"]]);
  assert.deepEqual(columns()[0], ["Needs you", []]);
});

test("doesn't move a task with unsaved changes", async () => {
  await world.open("t1");
  world.type("Description", "Pick B");
  await world.open();
  drag("dragstart", column("Needs you").querySelector("a"));
  drag("drop", column("To Do"));
  await settle();

  // To Do would start an agent on the old text
  assert.deepEqual(world.of("move"), []);
  assert.match(world.find('[role="alert"]').textContent, /unsaved changes\. Open it and save them first\./);
});

test("says that it is loading", async () => {
  world.answers.list = later().promise;
  await world.open();

  assert.match(world.text(), /Loading tasks…/);
});

test("moves one card at a time", async () => {
  await world.open();
  world.answers.move = later().promise;
  drag("dragstart", column("Needs you").querySelector("a"));
  drag("drop", column("To Do"));
  drag("dragstart", column("Backlog").querySelector("a"));
  drag("drop", column("Done"));
  await settle();

  assert.equal(world.of("move").length, 1);
});

test("accepts no card where the agent decides, or where it already is", async () => {
  await world.open();
  drag("dragstart", column("Backlog").querySelector("a"));
  for (const name of ["In Progress", "Needs you", "Backlog"]) {
    assert.equal(drag("dragover", column(name)).defaultPrevented, false, name);
    drag("drop", column(name));
  }
  await settle();

  assert.deepEqual(world.of("move"), []);
});

test("a refresh waits until a card has been dropped", async () => {
  await world.open();
  const dragged = column("Needs you").querySelector("a");
  drag("dragstart", dragged);
  world.answers.list = { ok: { ...LIST, columns: LIST.columns.map((each) => ({ ...each, cards: [] })) } };
  await pass(15_000);
  assert.equal(dragged.isConnected, true);

  drag("dragend", dragged);
  assert.equal(dragged.isConnected, false);
});

test("refuses another version of OpenHands' App features", () => {
  assert.throws(() => activate({ apiVersion: "2" }), /needs host API 1/);
});
