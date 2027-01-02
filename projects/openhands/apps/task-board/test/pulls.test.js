import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { settle, start } from "./helpers.js";

let world;
beforeEach(() => {
  world = start();
});
afterEach(() => world.stop());

const PULL = {
  number: 234,
  title: "<img src=x> Review a patch",
  url: "https://github.com/o/r/pull/234",
  approve: { isOpen: true, hint: "Merges commit sha-1.", commit: "sha-1" },
};
const dialog = () => world.find("dialog");
const open = async () => {
  await world.open();
  await world.click("Pull requests");
};

test("approves the commit on the screen once, and then says so", async () => {
  world.answers.pulls = { ok: { pulls: [PULL] } };
  await open();
  assert.equal(dialog().querySelector("img"), null);
  assert.equal(dialog().querySelector("li a").href, PULL.url);

  let answer;
  world.answers["approve-pull"] = new Promise((resolve) => {
    answer = resolve;
  });
  const approve = dialog().querySelector("li button");
  approve.click();
  approve.click();
  answer({ ok: { pull: { ...PULL, approve: { isOpen: false, hint: "Approved.", commit: "sha-1" } } } });
  await settle();

  assert.deepEqual(world.of("approve-pull"), [{ do: "approve-pull", number: 234, commit: "sha-1" }]);
  assert.match(dialog().textContent, /Approved\./);
  assert.equal(dialog().querySelector("li button"), null);
});

test("says why one wasn't approved, and lets me try again", async () => {
  world.answers.pulls = { ok: { pulls: [PULL] } };
  world.answers["approve-pull"] = { error: "invalid", message: "The code changed." };
  await open();
  world.answers.pulls = { ok: { pulls: [{ ...PULL, approve: { ...PULL.approve, commit: "sha-2" } }] } };
  dialog().querySelector("li button").click();
  await settle(); // The refusal, then the new list
  await settle();
  assert.match(dialog().querySelector('[role="alert"]').textContent, /#234: The code changed\./);

  dialog().querySelector("li button").click();
  await settle();

  assert.deepEqual(world.of("approve-pull").map(({ commit }) => commit), ["sha-1", "sha-2"]);
});

test("doesn't say that none are open when it couldn't ask", async () => {
  await open();
  assert.match(dialog().textContent, /No pull requests are open/);

  world.answers.pulls = { error: "invalid", message: "GitHub can't be asked." };
  await open();
  assert.match(dialog().textContent, /GitHub can't be asked/);
  assert.doesNotMatch(dialog().textContent, /No pull requests are open/);
});
