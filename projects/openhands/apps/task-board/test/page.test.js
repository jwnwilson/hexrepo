import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

import { newMemory, openPage, STYLES } from "../extension.js";
import { later, LIST, settle, start, TASK } from "./helpers.js";

let world;
afterEach(() => world.stop());

test("another app can show the page, with its own server and addresses", async () => {
  world = start();
  const asked = [];
  const visited = [];
  const app = {
    ask: async (request) => {
      asked.push(request);
      return request.do === "read" ? { ok: TASK } : { ok: LIST };
    },
    address: (id) => (id ? `/?at=board/${id}` : "/?at=board"),
    navigate: (to) => visited.push(to),
  };
  const [container, memory] = [world.find("main"), newMemory()];

  let close = openPage({ ...app, container, task: null, memory });
  await settle();
  const card = world.all("a").find(({ dataset }) => dataset.card === "t1");
  assert.equal(card.getAttribute("href"), "/?at=board/t1");
  card.click();
  close();
  assert.equal(container.childElementCount, 0);

  close = openPage({ ...app, container, task: "t1", memory });
  await settle();
  await world.click("Close");
  close();

  assert.deepEqual(visited, ["/?at=board/t1", "/?at=board"]);
  assert.ok(asked.some((request) => request.do === "read" && request.id === "t1"));
  assert.deepEqual(world.asked, [], "it asked OpenHands");
});

test("another app can set every colour", () => {
  world = start();
  const named = STYLES.match(/--(yours|working|done): [^;]+;/g);
  assert.deepEqual(named, [
    "--yours: var(--board-yours, #f0b04a);",
    "--working: var(--board-working, #7eb0ff);",
    "--done: var(--board-done, #72c69a);",
  ]);
});

test("a slow archive doesn't bring back an owner who has left", async () => {
  world = start();
  const archived = later();
  const visited = [];
  const ask = async ({ do: kind }) => (kind === "archive" ? archived.promise : { ok: kind === "read" ? TASK : LIST });
  const app = { ask, address: (id) => id ?? "board", navigate: (to) => visited.push(to) };

  const close = openPage({ ...app, container: world.find("main"), task: "t1", memory: newMemory() });
  await settle();
  await world.click("Archive");
  close();
  archived.answer({ ok: {} });
  await settle();

  assert.deepEqual(visited, []);
});
