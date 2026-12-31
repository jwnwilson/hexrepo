// On a small screen, one column shows at a time, and tabs choose which. The styles hide the others.
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { LIST, pass, settle, start } from "./helpers.js";

let world;
beforeEach(() => {
  world = start();
});
afterEach(() => world.stop());

const tabs = () => world.all(".tabs button");
const tab = (name) => tabs().find(({ textContent }) => textContent.startsWith(name));
const chosen = () => tabs().filter((each) => each.getAttribute("aria-pressed") === "true").map(({ textContent }) => textContent);
const shown = () => world.all(".columns [data-shown]").map((column) => column.getAttribute("aria-label"));
const without = (...titles) => ({
  ok: { ...LIST, columns: LIST.columns.map((column) => (titles.includes(column.title) ? { ...column, cards: [] } : column)) },
});

test("has a tab for each column, and starts where the owner is needed", async () => {
  await world.open();

  assert.deepEqual(tabs().map(({ textContent }) => textContent), ["Backlog 1", "To Do 0", "In Progress 0", "Needs you 1", "Done 0"]);
  assert.deepEqual(chosen(), ["Needs you 1"]);
  assert.deepEqual(shown(), ["Needs you"]);
});

for (const [name, empty] of [
  ["nothing needs the owner", ["Needs you"]],
  ["there are no tasks", ["Needs you", "Backlog"]],
]) {
  test(`starts at the first column if ${name}`, async () => {
    world.answers.list = without(...empty);
    await world.open();

    assert.deepEqual(shown(), ["Backlog"]);
  });
}

test("stays on the chosen column after a refresh, and after a task", async () => {
  await world.open();
  tab("Backlog").focus();
  tab("Backlog").click();
  assert.deepEqual(shown(), ["Backlog"]);
  assert.equal(world.window.document.activeElement, tab("Backlog"));

  world.answers.list = without("Needs you");
  await pass(15_000);
  assert.deepEqual(chosen(), ["Backlog 1"]);
  assert.equal(world.window.document.activeElement, tab("Backlog"));

  await world.open("t1");
  await world.open();
  assert.deepEqual(shown(), ["Backlog"]);
});

test("doesn't jump to another column by itself", async () => {
  world.answers.list = without("Needs you");
  await world.open();
  world.answers.list = { ok: LIST };
  await pass(15_000);

  assert.deepEqual(chosen(), ["Backlog 1"]);
});

test("a card can be dropped on a tab, but not where the agent decides", async () => {
  await world.open();
  const fire = (kind, target) => {
    const event = new world.window.Event(kind, { bubbles: true, cancelable: true });
    target.dispatchEvent(event);
    return event.defaultPrevented;
  };
  fire("dragstart", world.find('section[aria-label="Needs you"] a'));
  assert.equal(fire("dragover", tab("In Progress")), false);
  assert.ok(tab("To Do").hasAttribute("data-accepts"));
  assert.equal(fire("dragover", tab("To Do")), true);
  fire("drop", tab("To Do"));
  await settle();

  assert.deepEqual(world.of("move"), [{ do: "move", id: "t1", from: "Blocked", to: "To Do" }]);
});

test("starts where the owner is needed each time it opens, until a tab is chosen", async () => {
  world.answers.list = without("Needs you");
  await world.open();
  world.answers.list = { ok: LIST };

  await world.open("t1");
  await world.open(); // First with the list from before, then with the new one
  assert.deepEqual(shown(), ["Needs you"]);
});
