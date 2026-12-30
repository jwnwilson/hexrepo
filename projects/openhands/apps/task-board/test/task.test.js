import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { DOWN, TASK, later, pass, settle, start } from "./helpers.js";

let world;
beforeEach(async () => {
  world = start();
  await world.open("t1");
});
afterEach(() => world.stop());

const reply = (text, id = "c2") => ({ id, author: "You", writtenAt: "2027-01-05T09:01:00+00:00", parts: [{ text, link: null }] });
const changed = (task) => ({ error: "changed", message: "This task changed in Notion. Your text is still here.", task });
const alerts = () => world.all('[role="alert"]').map(({ textContent }) => textContent);

test("shows a task and its messages, as text", () => {
  assert.equal(world.field("Title").value, "Date format");
  assert.equal(world.field("Description").value, "Pick one");
  assert.deepEqual([...world.field("Status").options].map(({ value }) => value), TASK.statuses);
  assert.match(world.text(), /Agent.*<script>A or B\?<\/script> docs/);
  assert.equal(world.find("main script"), null);
  const links = world.all("main a[target]").map((link) => [link.textContent, link.href, link.rel]);
  assert.deepEqual(links, [
    ["Pull request", "https://github.com/o/r/pull/7", "noopener noreferrer"],
    ["docs", "https://example.com/", "noopener noreferrer"],
  ]);
});

test("saves only what I changed", async () => {
  assert.equal(world.button("Save").disabled, true);
  world.type("Title", "Date formats ");
  world.answers.save = { ok: { ...TASK, title: "Date formats", version: "v2" } };
  await world.click("Save");

  assert.deepEqual(world.of("save"), [{ do: "save", id: "t1", version: "v1", title: "Date formats" }]);
  assert.equal(world.field("Title").value, "Date formats");
  assert.equal(world.button("Save").disabled, true);
});

test("sets a status only when I confirm it, and not over text I haven't saved", async () => {
  // The arrow keys pass To Do on the way to Done, and To Do starts an agent
  world.answers.save = { ok: { ...TASK, status: "To Do", version: "v2" } };
  world.type("Status", "Done");
  world.type("Status", "To Do");
  await pass(15_000);
  assert.deepEqual(world.of("save"), []);
  assert.equal(world.field("Status").value, "To Do");

  await world.click("Change status");
  assert.deepEqual(world.of("save"), [{ do: "save", id: "t1", version: "v1", status: "To Do" }]);

  world.type("Description", "Pick B");
  // Or an agent could start on the old text
  assert.equal(world.field("Status").disabled, true);
  assert.match(world.text(), /Save your changes before you change the status\./);
});

test("puts the status back when saving it fails", async () => {
  world.answers.save = DOWN;
  world.type("Status", "Done");
  await world.click("Change status");

  assert.equal(world.field("Status").value, "Blocked");
  assert.match(alerts().join(), /Notion can't be reached/);
});

test("a refresh shows what is new and keeps what I typed", async () => {
  world.type("Title", "Mine");
  world.type("Reply", "Use B");
  world.answers.read = { ok: { ...TASK, status: "In Review", messages: [...TASK.messages, reply("Hm")] } };
  await pass(15_000);

  assert.equal(world.field("Title").value, "Mine");
  assert.equal(world.field("Reply").value, "Use B");
  assert.equal(world.field("Status").value, "In Review");
  assert.match(world.text(), /Hm/);
  assert.deepEqual(alerts(), []);
});

test("leaving and coming back keeps what I typed", async () => {
  world.type("Description", "Mine");
  world.type("Reply", "Use B");
  await world.open("");
  await world.open("t1");

  assert.equal(world.field("Description").value, "Mine");
  assert.equal(world.field("Reply").value, "Use B");
});

for (const [choice, saved, shown] of [
  ["Use mine", [{ do: "save", id: "t1", version: "v2", text: "Mine" }], "Mine"],
  ["Use the new one", [], "Theirs"],
]) {
  test(`shows both versions when the task changed: ${choice}`, async () => {
    world.type("Description", "Mine");
    const newer = { ...TASK, text: "Theirs", version: "v2" };
    world.answers.save = changed(newer);
    world.answers.read = { ok: newer };
    await world.click("Save");

    assert.equal(world.of("save").length, 1);
    assert.equal(world.field("Description").value, "Mine");
    assert.match(world.text(), /Theirs/);
    assert.equal(world.button("Save").disabled, true);
    assert.equal(alerts().length, 1);

    world.answers.save = { ok: { ...newer, text: shown, version: "v3" } };
    await world.click(choice);
    if (saved.length > 0) await world.click("Save");
    assert.deepEqual(world.of("save").slice(1), saved);
    assert.equal(world.field("Description").value, shown);
    assert.deepEqual(alerts(), []);
  });
}

test("saves again by itself when only the status had changed", async () => {
  world.type("Title", "Mine");
  world.answers.save = changed({ ...TASK, status: "In Progress", version: "v2" });
  await world.click("Save");

  assert.deepEqual(world.of("save").map(({ version }) => version), ["v1", "v2"]);
});

test("a text the board can't edit is read-only", async () => {
  world.answers.read = { ok: { ...TASK, text: null } };
  await pass(15_000);

  assert.equal(world.field("Description").readOnly, true);
  assert.match(world.text(), /This text can't be edited here\. Edit it in Notion\./);
});

test("sends a reply once, however often I click", async () => {
  assert.equal(world.button("Send").disabled, true);
  world.type("Reply", "Use B");
  const sent = later();
  world.answers.reply = sent.promise;
  world.button("Send").click();
  world.button("Send").click();
  await settle();
  assert.deepEqual(world.of("reply"), [{ do: "reply", id: "t1", text: "Use B", after: "c1" }]);

  sent.answer({ ok: { ...TASK, messages: [...TASK.messages, reply("Use B")] } });
  await settle();
  assert.equal(world.field("Reply").value, "");
  assert.match(world.text(), /You.*Use B/);
});

test("a second try says what I had seen at the first one", async () => {
  // So that the server can tell whether the first one arrived
  world.type("Reply", "Use B");
  world.answers.reply = DOWN;
  await world.click("Send");
  assert.equal(world.field("Reply").value, "Use B");
  assert.match(alerts().join(), /Notion can't be reached/);

  world.answers.read = { ok: { ...TASK, messages: [...TASK.messages, reply("Use B")] } };
  await pass(15_000);
  await world.click("Send");
  assert.deepEqual(world.of("reply").map(({ after }) => after), ["c1", "c1"]);
});

test("a reply sent while I looked elsewhere is not lost or sent again", async () => {
  world.type("Reply", "Use B");
  const sent = later();
  world.answers.reply = sent.promise;
  await world.click("Send");
  await world.open("");
  await world.open("t1");
  assert.equal(world.button("Send").disabled, true);

  sent.answer({ ok: { ...TASK, messages: [...TASK.messages, reply("Use B")] } });
  await settle();
  assert.equal(world.field("Reply").value, "");
  assert.match(world.text(), /You.*Use B/);
});

test("cannot reply when no agent would read it", async () => {
  world.answers.read = { ok: { ...TASK, status: "Done", reply: { isOpen: false, hint: "Set the status to To Do." } } };
  await pass(15_000);

  assert.equal(world.field("Reply").disabled, true);
  assert.equal(world.button("Send").disabled, true);
  assert.match(world.text(), /Set the status to To Do\./);
});

test("a deleted task still gives back what I typed", async () => {
  world.type("Reply", "Use B");
  await world.open("");
  world.answers.read = { error: "gone", message: "This task was deleted." };
  await world.open("t1");

  assert.match(world.text(), /This task was deleted\..*Use B/);
});

test("goes back to the board", async () => {
  world.all("a").find(({ textContent }) => textContent.includes("All tasks")).click();
  assert.deepEqual(world.visited, ["/extensions/task-board/board"]);
});

test("a read from before my save doesn't bring the old text back", async () => {
  world.type("Description", "Mine");
  const save = later();
  const old = later();
  world.answers.save = save.promise;
  await world.click("Save");
  await world.open("");
  world.answers.read = old.promise;
  await world.open("t1");
  save.answer({ ok: { ...TASK, text: "Mine", version: "v2" } });
  await settle();
  old.answer({ ok: TASK });
  await settle();

  assert.equal(world.field("Description").value, "Mine");
});

test("a failed save doesn't hide that I'm signed out, and signing in clears it", async () => {
  world.type("Title", "Mine");
  world.answers.save = DOWN;
  await world.click("Save");
  world.answers.read = new Response("{}", { status: 401 });
  await pass(15_000);
  assert.match(alerts().join(), /You've been signed out\./);

  world.answers.save = new Response("{}", { status: 401 });
  await world.click("Save");
  world.answers.read = { ok: TASK };
  await pass(15_000);
  assert.deepEqual(alerts(), []);
  assert.equal(world.field("Title").value, "Mine");
});

test("an error that stays is not read out again at every refresh", async () => {
  world.type("Title", "Mine");
  world.answers.save = DOWN;
  await world.click("Save");
  const [before] = world.all('[role="alert"]');
  await pass(15_000);

  assert.equal(world.all('[role="alert"]')[0], before);
});

test("typing on after someone else's change still ends in a choice", async () => {
  world.type("Description", "Mi");
  world.answers.read = { ok: { ...TASK, text: "Theirs", version: "v2" } };
  await pass(15_000);
  world.type("Description", "Mine");

  assert.equal(world.button("Save").disabled, true);
  assert.match(world.text(), /Theirs/);
});

test("a save that arrived without an answer leaves no draft", async () => {
  world.type("Title", "Mine ");
  world.answers.save = DOWN;
  await world.click("Save");
  world.answers.read = { ok: { ...TASK, title: "Mine", version: "v2" } };
  await pass(15_000);
  world.answers.read = { ok: { ...TASK, title: "Later", version: "v3" } };
  await pass(15_000);

  assert.equal(world.field("Title").value, "Later");
  assert.equal(world.button("Save").disabled, true);
});

test("a second try of a save that had arrived is not an error", async () => {
  world.type("Title", "Mine");
  world.answers.save = changed({ ...TASK, title: "Mine", version: "v2" });
  await world.click("Save");

  assert.equal(world.of("save").length, 1);
  assert.deepEqual(alerts(), []);
  assert.equal(world.button("Save").disabled, true);
});

test("nothing can be typed or changed while a request is on its way", async () => {
  world.type("Reply", "Use B");
  world.answers.reply = later().promise;
  await world.click("Send");

  for (const name of ["Title", "Description", "Reply"]) assert.equal(world.field(name).readOnly, true, name);
  assert.equal(world.field("Status").disabled, true);
});

test("says when a title or reply is too long, and cuts nothing", async () => {
  world.type("Reply", "x".repeat(1903));
  world.type("Title", "x".repeat(201));

  assert.equal(world.field("Reply").value.length, 1903);
  assert.equal(world.field("Title").value.length, 201);
  assert.match(world.text(), /3 characters too long/);
  assert.match(world.text(), /1 character too long/);
  assert.equal(world.button("Send").disabled, true);
  assert.equal(world.button("Save").disabled, true);
});

test("doesn't send a reply while the task has unsaved changes", async () => {
  world.type("Reply", "Use B");
  world.type("Description", "Pick B");

  // The agent would carry on with the old text
  assert.equal(world.button("Send").disabled, true);
  assert.match(world.text(), /Save your changes before you reply\./);
});

test("gives up on a request that never ends", async (context) => {
  const deadline = new AbortController();
  const limit = context.mock.method(AbortSignal, "timeout", () => deadline.signal);
  world.type("Reply", "Use B");
  world.answers.reply = later().promise;
  await world.click("Send");
  assert.equal(world.button("Send").disabled, true);
  assert.deepEqual(limit.mock.calls[0].arguments, [120_000]);

  deadline.abort();
  await settle();
  assert.match(alerts().join(), /The task board can't be reached/);
  assert.equal(world.button("Send").disabled, false);
  assert.equal(world.field("Reply").value, "Use B");
});

test("a late read of a page I left doesn't touch what I typed since", async () => {
  const old = later();
  world.answers.read = old.promise;
  await pass(15_000);
  world.answers.read = { ok: { ...TASK, title: "B", version: "v2" } };
  await world.open("");
  await world.open("t1");
  world.type("Title", TASK.title);
  old.answer({ ok: TASK });
  await settle();
  await world.open("");
  await world.open("t1");

  assert.equal(world.field("Title").value, TASK.title);
  assert.equal(world.button("Save").disabled, false);
});

test("says that it is loading", async () => {
  world.answers.read = later().promise;
  await world.open("t2");

  assert.match(world.text(), /Loading the task…/);
});

test("a second try with only another space says the same as the first", async () => {
  world.type("Reply", "Use B");
  world.answers.reply = DOWN;
  await world.click("Send");
  world.answers.read = { ok: { ...TASK, messages: [...TASK.messages, reply("Use B")] } };
  await pass(15_000);
  world.type("Reply", "Use B ");
  await world.click("Send");
  world.type("Reply", "Use C");
  await world.click("Send");

  assert.deepEqual(world.of("reply").map(({ after }) => after), ["c1", "c1", "c2"]);
});
