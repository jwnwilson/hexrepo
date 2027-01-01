import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { LIST, pass, start } from "./helpers.js";

const CLOSED = {
  title: "Closed",
  drop: "Closed",
  cards: [{ id: "t9", taskId: "HEX-9", title: "Dropped idea", status: "Closed", note: "", tags: [], canArchive: true }],
};
const KEY = "task-board.show-closed";

let world;
beforeEach(() => {
  world = start();
  // As the server does it: only with the column if asked
  Object.defineProperty(world.answers, "list", {
    get: () => ({ ok: world.of("list").at(-1).closed ? { ...LIST, columns: [...LIST.columns, CLOSED] } : LIST }),
  });
});
afterEach(() => world.stop());

const titles = () => world.all(".columns section").map(({ ariaLabel }) => ariaLabel);

test("hides closed tasks until I ask for them, also after a refresh and a reload", async () => {
  await world.open();
  assert.equal(titles().includes("Closed"), false);

  await world.click("Show closed");
  assert.equal(titles().at(-1), "Closed");
  assert.match(world.text(), /Dropped idea/);
  assert.match(world.text(), /1 task needs you/);
  await pass(15_000);
  assert.equal(titles().at(-1), "Closed");

  await world.open();
  assert.equal(titles().at(-1), "Closed");

  await world.click("Hide closed");
  assert.equal(titles().includes("Closed"), false);
  assert.equal(world.window.localStorage.getItem(KEY), null);
});

test("leaves the Closed tab when it goes away", async () => {
  await world.open();
  await world.click("Show closed");
  world.all(".tabs button").at(-1).click();
  assert.equal(world.find("section[data-shown]").ariaLabel, "Closed");

  await world.click("Hide closed");

  assert.equal(world.find("section[data-shown]").ariaLabel, "Needs you");
});

test("still shows them where the browser stores nothing", async () => {
  Object.defineProperty(world.window, "localStorage", {
    get() {
      throw new Error("denied");
    },
  });
  await world.open();

  await world.click("Show closed");

  assert.equal(titles().at(-1), "Closed");
});
