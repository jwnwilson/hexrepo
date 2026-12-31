import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { DOWN, HOME, TASK, later, pass, settle, start } from "./helpers.js";

let world;
beforeEach(async () => {
  world = start();
  await world.open("t1");
});
afterEach(() => world.stop());

const reply = (text, id = "c2") => ({ id, author: "Ana", isAgent: false, writtenAt: "2027-01-05T09:01:00+00:00", text });
/** What the owner reads, or the markdown while editing. */
const description = () => {
  const field = world.field("Description");
  return field.hidden ? world.find(".description .written").textContent : field.value;
};
const status = () => world.find(".status");
const choose = async (name) => {
  status().click();
  world.all('[role="menuitemradio"]').find(({ textContent }) => textContent.startsWith(name)).click();
  await settle();
};
const changed = (task) => ({ error: "changed", message: "This task changed in Notion. Your text is still here.", task });
const alerts = () => world.all('[role="alert"]').map(({ textContent }) => textContent);

test("shows a task and its messages, as text", () => {
  assert.equal(world.field("Title").value, "Date format");
  assert.equal(description(), "Pick one");
  assert.deepEqual(
    world.all('[role="menuitemradio"]').map(({ textContent }) => textContent),
    ["Blocked", "Backlog", "To DoAn agent starts on it", "In Review", "Done"],
  );
  assert.match(world.text(), /Agent.*Well, <script>A or B\?<\/script> docs/);
  assert.match(world.find("aside").textContent, /PriorityHigh/);
  assert.equal(world.find("main script"), null);
  const links = world.all("dialog a[target]").map((link) => [link.textContent, link.href, link.rel]);
  assert.deepEqual(links, [
    ["Pull request", "https://github.com/o/r/pull/7", "noopener noreferrer"],
    ["Open in Notion", "https://www.notion.so/t1", "noopener noreferrer"],
    ["docs", "https://example.com/", "noopener noreferrer"],
  ]);
});

const typeLink = (link) => {
  world.field("Link to a pull request").value = link;
};

test("changes the pull request, and keeps what I typed", async () => {
  world.type("Title", "Date formats");
  await world.click("Change pull request");
  assert.equal(world.field("Link to a pull request").value, TASK.pullRequest);

  typeLink(" https://github.com/o/r/pull/85/files ");
  world.answers.save = { ok: { ...TASK, version: "v2", pullRequest: "https://github.com/o/r/pull/85" } };
  await world.click("Save link");

  assert.deepEqual(world.of("save"), [{ do: "save", id: "t1", version: "v1", pullRequest: "https://github.com/o/r/pull/85/files" }]);
  assert.equal(world.find("aside a").href, "https://github.com/o/r/pull/85");
  assert.equal(world.find("dialog.small"), null);
  assert.equal(world.field("Title").value, "Date formats");
  assert.equal(world.of("list").length, 2);
});

test("says why a link was refused, and tries again on the newest version", async () => {
  await world.click("Change pull request");
  world.answers.save = { error: "changed", message: "This task changed.", task: { ...TASK, version: "v2", pullRequest: null } };
  typeLink("https://github.com/o/r/pull/85");
  await world.click("Save link");

  assert.deepEqual(world.all('[role="alert"]').map(({ textContent }) => textContent), ["This task changed."]);
  assert.equal(world.field("Link to a pull request").value, "https://github.com/o/r/pull/85");

  world.answers.save = { ok: { ...TASK, version: "v3" } };
  await world.click("Save link");

  assert.equal(world.of("save")[1].version, "v2");
  assert.equal(world.find('[role="alert"]'), null);
});

test("an earlier save that arrived doesn't make a refused link look saved", async () => {
  world.type("Title", "Mine");
  world.answers.save = DOWN;
  await world.click("Save");
  await world.click("Change pull request");
  // Only its answer was lost
  world.answers.save = { error: "changed", message: "This task changed.", task: { ...TASK, title: "Mine", version: "v2" } };
  typeLink("https://github.com/o/r/pull/99");
  await world.click("Save link");

  assert.match(world.find("dialog.small").textContent, /This task changed/);
});

test("offers to add a pull request when there is none", async () => {
  world.answers.read = { ok: { ...TASK, pullRequest: null } };
  await world.open("t1");
  await world.click("Add a pull request");

  assert.equal(world.field("Link to a pull request").value, "");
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

test("sets the status I choose, not one I pass, and not over text I haven't saved", async () => {
  // The arrow keys pass To Do on the way to Done, and To Do starts an agent
  world.answers.save = { ok: { ...TASK, status: "To Do", version: "v2" } };
  const press = (key) =>
    world.window.document.activeElement.dispatchEvent(
      new world.window.KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }),
    );
  status().click();
  for (const key of ["ArrowDown", "ArrowDown", "Escape"]) press(key);
  await settle();
  assert.deepEqual(world.of("save"), []);
  assert.equal(world.find('[role="menu"]').hidden, true);

  await choose("To Do");
  assert.deepEqual(world.of("save"), [{ do: "save", id: "t1", version: "v1", status: "To Do" }]);

  world.type("Description", "Pick B");
  // Or an agent could start on the old text
  assert.equal(status().disabled, true);
});

test("puts the status back when saving it fails", async () => {
  world.answers.save = DOWN;
  await choose("Done");

  assert.equal(status().textContent, "Blocked");
  assert.match(alerts().join(), /Notion can't be reached/);
});

test("a refresh shows what is new and keeps what I typed", async () => {
  world.type("Title", "Mine");
  world.type("Reply", "Use B");
  world.answers.read = { ok: { ...TASK, status: "In Review", messages: [...TASK.messages, reply("Hm")] } };
  await pass(15_000);

  assert.equal(world.field("Title").value, "Mine");
  assert.equal(world.field("Reply").value, "Use B");
  assert.equal(status().textContent, "In Review");
  assert.match(world.text(), /Hm/);
  assert.deepEqual(alerts(), []);
});

test("leaving and coming back keeps what I typed", async () => {
  await world.click("Edit");
  world.type("Description", "Mine");
  world.type("Reply", "Use B");
  await world.open("");
  await world.open("t1");

  assert.equal(description(), "Mine");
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
    assert.equal(description(), "Mine");
    assert.match(world.text(), /Theirs/);
    assert.equal(world.button("Save").disabled, true);
    assert.equal(alerts().length, 1);

    world.answers.save = { ok: { ...newer, text: shown, version: "v3" } };
    await world.click(choice);
    if (saved.length > 0) await world.click("Save");
    assert.deepEqual(world.of("save").slice(1), saved);
    assert.equal(description(), shown);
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
  const text = (key) => `Mine\n\n![A plan](https://files.example/a.png?X-Amz-Date=${key})`;
  world.answers.read = { ok: { ...TASK, text: null, readOnlyText: text(1) } };
  await pass(15_000);

  assert.equal(world.button("Edit").hidden, true);
  assert.equal(description(), "Mine");
  const image = world.find(".description img");
  assert.equal(image.alt, "A plan");
  // Notion gives the picture a new address each time
  world.answers.read = { ok: { ...TASK, text: null, readOnlyText: text(2) } };
  await pass(15_000);
  assert.equal(world.find(".description img"), image);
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
  assert.match(world.text(), /Ana.*Use B/);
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
  assert.match(world.text(), /Ana.*Use B/);
});

test("cannot reply when no agent would read it", async () => {
  world.answers.read = { ok: { ...TASK, status: "Done", reply: { isOpen: false, hint: "Set the status to To Do." } } };
  await pass(15_000);

  assert.equal(world.field("Reply").hidden, true);
  assert.equal(world.button("Send").hidden, true);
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
  await world.click("Close");
  world.find("dialog").dispatchEvent(new world.window.Event("cancel", { cancelable: true })); // Esc
  assert.deepEqual(world.visited, [HOME, HOME]);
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

  assert.equal(description(), "Mine");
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
  assert.equal(status().disabled, true);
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
  assert.equal(world.button("Send").closest(".bar").hidden, true);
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

test("shows what I typed as markdown before I save it", async () => {
  await world.click("Edit");
  world.type("Description", "Use **B**");
  await world.click("Preview");

  assert.equal(world.find(".description strong").textContent, "B");
  assert.equal(world.button("Save").disabled, false);
});

test("adds a picture by its link", async () => {
  const submit = () => world.find(".image-form").dispatchEvent(new world.window.Event("submit", { cancelable: true }));
  await world.click("Edit");
  await world.click("Add an image");
  world.type("Link to the image", "http://example.com/a.png");
  submit();
  assert.match(world.find(".image-form").textContent, /must start with https/);
  assert.equal(description(), "Pick one");

  world.type("Link to the image", "https://example.com/a.png");
  world.type("What it shows", "A [plan]");
  submit();
  assert.match(description(), /!\[A plan\]\(<https:\/\/example\.com\/a\.png>\)/);
});

test("archives the task and goes back to the board", async () => {
  await world.click("Archive");

  assert.deepEqual(world.of("archive"), [{ do: "archive", isArchived: true, id: "t1" }]);
  assert.deepEqual(world.visited, [HOME]);
  assert.match(world.text(), /Archived Date format/);
});

test("says why a task can't be archived", async () => {
  world.answers.read = { ok: { ...TASK, canArchive: false, archiveHint: "An agent is working on this." } };
  await pass(15_000);

  assert.equal(world.button("An agent is working on this.").disabled, true);
});

test("an archived task can be restored, but not started", async () => {
  world.answers.read = { ok: { ...TASK, isArchived: true } };
  await pass(15_000);
  assert.equal(status().disabled, true);
  assert.equal(world.button("Archive").hidden, true);

  world.answers.read = { ok: TASK };
  await world.click("Restore");
  assert.deepEqual(world.of("archive"), [{ do: "archive", isArchived: false, id: "t1" }]);
  assert.equal(status().disabled, false);
  assert.equal(world.find(".banner").hidden, true);
});

test("stays in full screen for the next task", async () => {
  await world.click("Full screen");
  await world.open("");
  await world.open("t2");

  assert.equal(world.find("dialog").hasAttribute("data-wide"), true);
  assert.ok(world.button("Exit full screen"));
});

test("doesn't offer to save my text over one with files from Notion", async () => {
  world.type("Description", "Mine");
  const readOnlyText = "Theirs ![Plan](https://files.example/a.png?X-Amz-Date=1)";
  world.answers.read = { ok: { ...TASK, text: null, readOnlyText, version: "v2" } };
  await pass(15_000);

  assert.match(world.find(".clash").textContent, /Theirs.*can only be edited in Notion/);
  assert.equal(world.button("Use mine"), undefined);
  assert.equal(description(), "Mine");
});

test("says who wrote each message, and sets the agent's apart", async () => {
  const [agent] = TASK.messages;
  const people = [reply("Blue"), { ...reply("Navy", "c3"), author: "<b>Ben</b>" }];
  world.answers.read = { ok: { ...TASK, messages: [agent, ...people] } };
  await pass(15_000);

  const drawn = [...document.querySelectorAll(".message")];
  assert.deepEqual(
    drawn.map((message) => [message.querySelector("strong").textContent, message.classList.contains("mine")]),
    [["Agent", false], ["Ana", true], ["<b>Ben</b>", true]],
  );
});

const REVIEW = { ...TASK, status: "In Review", approve: { isOpen: true, hint: "It merges once its checks pass.", commit: "sha-1" } };
const approving = () => world.find(".approve");

test("approves the commit I see once, however often I click", async () => {
  world.answers.read = { ok: REVIEW };
  await world.open("t1");
  assert.match(approving().textContent, /It merges once its checks pass\./);
  const { promise, answer } = later();
  world.answers.approve = promise;

  world.button("Approve").click();
  world.button("Approve").click();
  answer({ ok: { ...REVIEW, approve: { isOpen: false, hint: "Approved." } } });
  await settle();

  assert.deepEqual(world.of("approve"), [{ do: "approve", id: "t1", commit: "sha-1" }]);
  assert.equal(world.button("Approve").hidden, true);
  assert.match(approving().textContent, /Approved\./);
});

test("says why an approval didn't work, and shows the task as it is now", async () => {
  world.answers.read = { ok: REVIEW };
  await world.open("t1");
  world.answers.approve = { ...changed({ ...REVIEW, approve: { ...REVIEW.approve, commit: "sha-2" } }), message: "It wasn't approved." };

  await world.click("Approve");
  assert.deepEqual(alerts(), ["It wasn't approved."]);
  await world.click("I looked again");
  await world.click("Approve");

  assert.deepEqual(world.of("approve").map(({ commit }) => commit), ["sha-1", "sha-2"]);
});

test("never moves the button to newer code while the task is open", async () => {
  world.answers.read = { ok: REVIEW };
  await world.open("t1");
  world.answers.read = { ok: { ...REVIEW, approve: { ...REVIEW.approve, commit: "sha-2" } } };
  await pass(15_000);

  assert.equal(world.button("Approve").hidden, true);
  assert.match(approving().textContent, /code changed/);
  await world.click("I looked again");
  await world.click("Approve");

  assert.deepEqual(world.of("approve").map(({ commit }) => commit), ["sha-2"]);
});

test("offers to approve only what is ready, and not over unsaved changes", async () => {
  assert.equal(approving().hidden, true);

  world.answers.read = { ok: REVIEW };
  await world.open("t1");
  assert.equal(approving().hidden, false);
  world.type("Title", "Another title");
  assert.equal(approving().hidden, true);
});

for (const [name, approve] of [["knows no approvals", undefined], ["names no commit", { isOpen: true, hint: "" }]]) {
  test(`works with an older server, which ${name}`, async () => {
    world.answers.read = { ok: { ...REVIEW, approve } };
    await world.open("t1");

    assert.equal(world.button("Approve").hidden, true);
    assert.equal(world.field("Title").value, "Date format");
  });
}
