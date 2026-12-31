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
  world.all(".columns section").map((column) => [
    column.getAttribute("aria-label"),
    [...column.querySelectorAll("a")].map((card) => card.querySelector(".name").textContent),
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
    ["Backlog", ["<img src=x onerror=alert(1)>"]],
    ["To Do", []],
    ["In Progress", []],
    ["Needs you", ["Date format"]],
    ["Done", []],
  ]);
  assert.equal(world.find("main img"), null);
  assert.match(world.text(), /Agents are taking tasks/);
  assert.match(world.text(), /1 task needs you/);
  assert.match(column("Needs you").textContent, /HEX-7.*Question.*High/);
  assert.equal(column("Backlog").querySelector(".task-id"), null);
  assert.deepEqual(world.sentTo, { url: "/board-api/ask", method: "POST", type: "application/json" });
});

test("says why no task will start, also while the service is on", async () => {
  world.answers.list = { ok: { ...LIST, isOn: true, notice: "The limit is reached." } };
  await world.open();

  assert.match(world.text(), /The limit is reached\./);
  assert.doesNotMatch(world.text(), /Agents are taking tasks/);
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
    assert.deepEqual(columns()[3], ["Needs you", ["Date format"]]);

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
  assert.deepEqual(columns()[1], ["To Do", ["Date format"]]);
  assert.deepEqual(columns()[3], ["Needs you", []]);

  move.answer(DOWN);
  await settle();
  assert.deepEqual(columns()[3], ["Needs you", ["Date format"]]);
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

  assert.deepEqual(columns()[1], ["To Do", ["Date format"]]);
  assert.deepEqual(columns()[3], ["Needs you", []]);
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

test("archives a card at once, and Undo brings it back", async () => {
  await world.open();
  const archive = later();
  world.answers.archive = archive.promise;
  await world.click("Archive Date format");
  world.answers.list = DOWN;
  archive.answer({ ok: {} });
  await settle();

  assert.deepEqual(world.of("archive"), [{ do: "archive", id: "t1", isArchived: true }]);
  assert.deepEqual(columns()[3], ["Needs you", []]);
  assert.match(world.find('[role="status"]').textContent, /Archived Date format/);

  world.answers.list = { ok: LIST };
  await world.click("Undo");
  assert.deepEqual(world.of("archive")[1], { do: "archive", id: "t1", isArchived: false });
  assert.deepEqual(columns()[3], ["Needs you", ["Date format"]]);
  assert.equal(world.button("Undo"), undefined);
});

test("a card that couldn't be archived stays, and says why", async () => {
  await world.open();
  world.answers.archive = { error: "invalid", message: "An agent is working on this." };
  await world.click("Archive Date format");

  assert.deepEqual(columns()[3], ["Needs you", ["Date format"]]);
  assert.match(world.find('[role="alert"]').textContent, /An agent is working on this/);
  assert.equal(world.button("Undo"), undefined);
});

test("offers Undo for ten seconds, also on the next page", async () => {
  await world.open();
  await world.click("Archive Date format");
  await pass(6_000);
  await world.open("t2");
  assert.ok(world.button("Undo"));
  await pass(4_000);
  assert.equal(world.button("Undo"), undefined);
});

test("offers to archive only what may be archived", async () => {
  await world.open("t1");
  world.type("Reply", "Not an edit");
  world.type("Title", "Mine");
  const [backlog, ...rest] = LIST.columns;
  const cards = backlog.cards.map((card) => ({ ...card, canArchive: false }));
  world.answers.list = { ok: { ...LIST, columns: [{ ...backlog, cards }, ...rest] } };
  await world.open();

  assert.deepEqual(world.all(".slot button"), []);
});

test("restores a task from the archive", async () => {
  const [card] = LIST.columns[3].cards;
  world.answers.archived = { ok: { cards: [card] } };
  await world.open();
  await world.click("Archived");
  assert.equal(world.find("dialog a").getAttribute("href"), `${HOME}/t1`);

  world.answers.archive = DOWN;
  await world.click("Restore Date format");
  assert.match(world.find("dialog").textContent, /Notion can't be reached.*Date format/);

  world.answers.archive = { ok: {} };
  await world.click("Restore Date format");
  assert.deepEqual(world.of("archive").at(-1), { do: "archive", id: "t1", isArchived: false });
  assert.match(world.find("dialog").textContent, /No archived tasks/);
});

test("changes the Notion view, unless the server refuses it", async () => {
  await world.open();
  const link = world.all(".top a").find(({ textContent }) => textContent === "Notion view: For agents");
  assert.equal(link.href, "https://www.notion.so/tasks?v=1");

  await world.click("Change");
  world.type("Link to a Notion view", " https://example.com ");
  world.answers.view = { error: "invalid", message: "This isn't a link to a Notion view." };
  const submit = () => {
    world.find("dialog form").dispatchEvent(new world.window.Event("submit", { cancelable: true }));
    return settle();
  };
  await submit();
  assert.match(world.find('dialog [role="alert"]').textContent, /isn't a link to a Notion view/);

  world.answers.view = { ok: {} };
  world.answers.list = { ok: { ...LIST, view: { name: "Mine", url: null } } };
  await submit();
  await settle();
  assert.deepEqual(world.of("view"), Array(2).fill({ do: "view", link: "https://example.com" }));
  assert.equal(world.find("dialog"), null);
  assert.match(world.text(), /Notion view: Mine/);
});

test("offers another view when this one can't be opened", async () => {
  world.answers.list = { error: "unavailable", message: "Notion can't open this view." };
  await world.open();
  await world.click("Change");

  assert.match(world.text(), /Notion can't open this view/);
  assert.equal(world.field("Link to a Notion view").value, "");
});
