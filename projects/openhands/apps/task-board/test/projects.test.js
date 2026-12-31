import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { LIST, pass, settle, start } from "./helpers.js";

const OF = { t1: "aipet", t2: "Hexrepo" };
const WITH_PROJECTS = {
  ...LIST,
  projects: { default: "Hexrepo", names: ["aipet", "Hexrepo", "llm_trainer"] },
  columns: LIST.columns.map((column) => ({ ...column, cards: column.cards.map((card) => ({ ...card, project: OF[card.id] })) })),
};

let world;
beforeEach(() => {
  world = start();
  world.answers.list = { ok: WITH_PROJECTS };
});
afterEach(() => world.stop());

const shown = () => world.all(".card").map(({ dataset }) => dataset.card);
const pick = async (name) => {
  const field = world.field("Project");
  field.value = name;
  field.dispatchEvent(new world.window.Event("change", { bubbles: true }));
  await settle();
};

test("shows only the tasks of the project I pick, also after a refresh", async () => {
  await world.open();
  assert.deepEqual([...world.field("Project").options].map(({ textContent }) => textContent), ["All projects", "aipet", "Hexrepo", "llm_trainer"]);
  assert.deepEqual(shown(), ["t2", "t1"]);

  await pick("Hexrepo");
  assert.deepEqual(shown(), ["t2"]);
  assert.doesNotMatch(world.text(), /needs? you$/m);
  assert.equal(world.find(".jump").hidden, true);
  await pass(15_000);
  assert.deepEqual(shown(), ["t2"]);

  await pick("llm_trainer");
  assert.match(world.text(), /No tasks in this project\./);
  await pick("");
  assert.deepEqual(shown(), ["t2", "t1"]);
});

test("remembers the project after a reload, even if it has no tasks now", async () => {
  world.window.localStorage.setItem("task-board.project", "Old one");
  await world.open();

  assert.equal(world.field("Project").value, "Old one");
  assert.deepEqual(shown(), []);
  await pick("aipet");
  assert.equal(world.window.localStorage.getItem("task-board.project"), "aipet");
});

test("still filters where the browser stores nothing", async () => {
  Object.defineProperty(world.window, "localStorage", {
    get() {
      throw new Error("denied");
    },
  });
  await world.open();
  await pick("aipet");

  assert.deepEqual(shown(), ["t1"]);
});

test("changes the project for tasks without one", async () => {
  await world.open();
  assert.match(world.text(), /Default project: Hexrepo/);

  await world.click("Change default project");
  assert.equal(world.field("Name of the project").value, "Hexrepo");
  assert.equal(world.field("Name of the project").placeholder, "");
  world.type("Name of the project", " Tools ");
  world.answers.list = { ok: { ...WITH_PROJECTS, projects: { default: "Tools", names: ["Tools"] } } };
  await world.click("Save");

  assert.deepEqual(world.of("project"), [{ do: "project", name: "Tools" }]);
  assert.equal(world.find("dialog"), null);
  assert.match(world.text(), /Default project: Tools/);
});

test("shows nothing about projects in a tool without them", async () => {
  world.window.localStorage.setItem("task-board.project", "aipet");
  world.answers.list = { ok: LIST };
  await world.open();

  assert.equal(world.find(".projects").hidden, true);
  assert.deepEqual(shown(), ["t2", "t1"]);
});
