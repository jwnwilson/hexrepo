import assert from "node:assert/strict";
import { access } from "node:fs/promises";
import { join } from "node:path";
import { afterEach, it } from "node:test";
import {
	BACKGROUND_CONTEXT as context,
	type KindName,
	ThingsList,
	until,
	Workspace,
	type WorkspaceId,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Project } from "@earendil-works/pi-roam/v1/coding";
import { makeWorkspace, Things } from "@earendil-works/pi-roam/v1/server";
import { callAnswer, callsAnswer, thingsStore } from "@earendil-works/pi-roam/v1/testing";
import { sessionFor } from "../sessions.ts";
import { ConversationStore, type Row } from "../store.ts";
import { automations, chooseModel, eventually, piOf, startWorld, type World, webhooks } from "./world.ts";

let world: World;
afterEach(() => world.close());

const start = (conversation: string, text = "Fix the footer", project = "Hexrepo") => ({
	ask: "start",
	conversation,
	folder: join(world.folder, conversation),
	text,
	title: "Footer",
	project,
});
const send = (text: string) => ({ ask: "send", conversation: "c1", text });
const answers = () => world.ask({ ask: "last_message", conversation: "c1" });

async function stored(change?: Partial<Row>): Promise<Row> {
	return world.root(async (ctx) => {
		const store = await ctx.get(ConversationStore, {});
		const row = (await store.rows.one.page({ conversation: "c1" }, 1, ctx)).items[0]!;
		if (change) await store.save({ ...row, ...change }, ctx);
		return row;
	});
}

it("carries a task on after a restart, in one session", async () => {
	world = await startWorld(["Which footer?", "Done, blue."]);
	const status = { ask: "status", conversation: "c1" };
	assert.deepEqual(await world.ask(status), { ok: null });

	const before = new Date().toISOString();
	assert.deepEqual(await world.ask(start("c1")), { ok: null });
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });
	assert.deepEqual(await answers(), { ok: "Which footer?" });
	await access(join(world.folder, "c1"));
	const has = { ask: "has_message", conversation: "c1", text: "Fix the footer", since: before };
	assert.deepEqual(await world.ask(has), { ok: true });
	assert.deepEqual(await world.ask({ ...has, text: "Other" }), { ok: false });
	assert.deepEqual(await world.ask({ ...has, since: new Date(Date.now() + 1000).toISOString() }), { ok: false });
	const { session } = await stored();

	world = await world.restart();
	await world.ask(send("The blue one"));
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });
	assert.deepEqual(await answers(), { ok: "Done, blue." });
	assert.equal((await stored()).session, session);
});

it("sends a message once, whenever it crashed, and repeats one only in a later turn", async () => {
	world = await startWorld(["One", "Two", "Three"]);
	await world.ask(start("c1", "Go on"));
	await world.ended("c1");

	// It stopped just after sending: nothing recorded the delivery
	await stored({ delivered: false, started: false });
	assert.deepEqual(await world.ask({ ask: "status", conversation: "c1" }), { ok: null });
	await world.ask(start("c1", "Go on"));
	await world.ended("c1");
	assert.deepEqual(await answers(), { ok: "One" });

	// The owner's next reply has the same words
	await world.ask(send("Go on"));
	await world.ended("c1");
	assert.deepEqual(await answers(), { ok: "Two" });

	// It stopped before sending: a new message was only stored
	await stored({ request: "never-sent", delivered: false });
	await world.ask(send("Go on"));
	await world.ended("c1");
	assert.deepEqual(await answers(), { ok: "Three" });
});

it("says that a turn failed, and never repeats an old answer for it", async () => {
	world = await startWorld();
	await world.ask(start("c1"));

	assert.deepEqual(await world.ended("c1"), { ok: "error" });
	assert.deepEqual(await answers(), { ok: "" });
	const why = { ask: "failure", conversation: "c1" };
	assert.deepEqual(await world.ask(why), { ok: "No model is configured" });
	assert.deepEqual(await world.ask({ ...why, conversation: "c2" }), { error: "not_found" });
});

it("gives the model provider's own words for a failed turn, and nothing for one that worked", async () => {
	const refused = callsAnswer([]).replace("[]", "refused"); // The provider can't read it
	world = await startWorld(["One", refused]);
	const why = { ask: "failure", conversation: "c1" };
	await world.ask(start("c1"));
	await world.ended("c1");
	assert.deepEqual(await world.ask(why), { ok: "" });

	await world.ask(send("More"));
	assert.deepEqual(await world.ended("c1"), { ok: "error" });
	const { ok } = (await world.ask(why)) as { ok: string };
	assert.match(ok, /refused/);
});

it("works in the task's folder until it is stopped", async () => {
	world = await startWorld([callAnswer("bash", { command: "touch here; sleep 30" })]);
	await world.ask(start("c1"));
	const status = { ask: "status", conversation: "c1" };
	await eventually(() => access(join(world.folder, "c1", "here")));
	assert.deepEqual(await world.ask(status), { ok: "running" });

	assert.deepEqual(await world.ask({ ask: "stop", conversation: "c1" }), { ok: null });
	assert.deepEqual(await world.ended("c1"), { ok: "paused" });
});

it("counts a helper agent's work as the task's, and stops it too", async () => {
	// The helper follows the same script, but finds the folder there and so goes on working
	const work = callsAnswer([
		{ tool: "bash", args: { command: "mkdir begun || sleep 30" } },
		{ tool: "codemode", args: { code: 'await tools.pi__subagents__tools__spawn({ name: "helper", task: "Go" });' } },
	]);
	world = await startWorld([work, "My helper is on it."]);
	await world.ask(start("c1"));
	await eventually(async () => assert.deepEqual(await answers(), { ok: "My helper is on it." }));
	const status = { ask: "status", conversation: "c1" };
	assert.deepEqual(await world.ask(status), { ok: "running" });

	assert.deepEqual(await world.ask({ ask: "stop", conversation: "c1" }), { ok: null });
	assert.notDeepEqual(await world.ask(status), { ok: "running" });
});

it("gives a task's agent no way to schedule itself, which would wake a task that waits for the owner", async () => {
	const code = `return await tools.badlogic__automation__tools__schedule({ name: "CI", prompt: "Check CI", every: "1d" });`;
	const attempt = callAnswer("codemode", { code });
	world = await startWorld([attempt, "Done"], [await automations()]);
	await world.ask(start("c1"));
	await world.ended("c1");

	const { session } = await stored();
	const schedules = await world.root(async (ctx) => {
		const kind = "badlogic.automation.schedule" as KindName;
		const { list } = await ctx.get(ThingsList, { workspace: session, kind, from: "" });
		return (await until(list, () => true, ctx)).rows;
	});
	assert.deepEqual(schedules, []);
});

it("lets no agent make an automation, which a webhook could start without the owner", async () => {
	const make = { name: "CI", prompt: "Check CI", when: { kind: "daily", time: "09:00" } };
	const code = `return await tools.superdao__automations__automation__make(${JSON.stringify(make)});`;
	world = await startWorld([callAnswer("codemode", { code }), "Done"], [await webhooks()]);
	await world.ask(start("c1"));
	await world.ended("c1");

	const { session } = await stored();
	const made = await world.root(async (ctx) => {
		const kind = "superdao.automations.automation" as KindName;
		const { list } = await ctx.get(ThingsList, { workspace: session, kind, from: "" });
		return (await until(list, () => true, ctx)).rows;
	});
	assert.deepEqual(made, []);
	assert.deepEqual(await answers(), { ok: "Done" });
});

it("still sends a message after the owner chose schedule tools for the session", async () => {
	world = await startWorld(["One", "Two"], [await automations()]);
	await world.ask(start("c1"));
	await world.ended("c1");
	const { session } = await stored();
	await world.root(async (ctx) => {
		const place = withTicks(await ctx.get(Workspace, { workspace: session }), "make")!;
		const kind = "badlogic.automation.tools" as KindName;
		await place.makeThing({ kind, name: "Mine", input: { disabled: [] } }, ctx);
	});

	assert.deepEqual(await world.ask(send("Go on")), { ok: null });
	await world.ended("c1");
	assert.deepEqual(await answers(), { ok: "Two" });
});

it("treats an archived session as gone", async () => {
	world = await startWorld(["One"]);
	await world.ask(start("c1"));
	await world.ended("c1");
	const { session } = await stored();
	const things = await thingsStore(world.server.host, context);
	const { id: parent } = await projectOf("c1");
	await things.setArchived({ workspace: session, parent, archived: true }, context);

	assert.deepEqual(await world.ask({ ask: "status", conversation: "c1" }), { ok: null });
	assert.deepEqual(await answers(), { error: "not_found" });
	assert.deepEqual(await world.ask(send("Hello?")), { error: "not_found" });
});

it("checks on a waiting task without starting its worker", async () => {
	world = await startWorld(["One"]);
	await world.ask(start("c1"));
	await world.ended("c1");
	const { session } = await stored();
	const isRunning = async () => (await world.server.workers(context))[session]?.status === "running";
	await eventually(async () => assert.equal(await isRunning(), false));

	assert.deepEqual(await world.ask({ ask: "status", conversation: "c1" }), { ok: "finished" });
	assert.equal(await isRunning(), false);
});

/** A project as the owner makes one, below Pi unless `workspace` is another. */
async function makeProject(name: string, workspace?: WorkspaceId): Promise<WorkspaceId> {
	return world.root(async (ctx) => {
		const things = await ctx.get(Things, {});
		const input = { folder: world.folder };
		const place = { workspace: workspace ?? (await piOf(ctx)), name, by: { kind: "manual" }, input } as const;
		return (await makeWorkspace(things, Project, place, ctx)).workspace;
	});
}

/** The project that holds a task's session. */
async function projectOf(conversation: string) {
	return world.root(async (ctx) => {
		const workspace = (await sessionFor(conversation, ctx))!;
		const { parent } = await until((await ctx.get(Workspace, { workspace })).info, () => true, ctx);
		const place = await ctx.get(Workspace, { workspace: parent! });
		const { name, kind, parent: above } = await until(place.info, () => true, ctx);
		return { id: parent!, name, kind, isBelowPi: above === (await piOf(ctx)) };
	});
}

it("makes a task's project once, below Pi", async () => {
	world = await startWorld(["One", "Two", "Three"]);
	await world.ask(start("c1", "Go", "aipet"));
	const first = await projectOf("c1");
	assert.deepEqual(first, { id: first.id, name: "aipet", kind: Project.name, isBelowPi: true });
	await world.ended("c1");
	assert.deepEqual(await answers(), { ok: "One" });

	await world.ask(start("c2", "Go", "AIPET"));
	await world.ask(start("c3", "Go", "llm_trainer"));

	assert.equal((await projectOf("c2")).id, first.id);
	assert.equal((await projectOf("c3")).name, "llm_trainer");
});

it("finds a project by the same rules as the board", async () => {
	world = await startWorld(["One", "Two"]);
	const spaced = await makeProject("My  Tools");
	const sharp = await makeProject("Straße");

	await world.ask(start("c1", "Go", "my tools"));
	await world.ask(start("c2", "Go", "STRASSE"));

	assert.equal((await projectOf("c1")).id, spaced);
	assert.equal((await projectOf("c2")).id, sharp);
});

/** What a new task in Hexrepo ends with. */
async function endOf(conversation: string) {
	assert.deepEqual(await world.ask(start(conversation)), { ok: null });
	return [await world.ended(conversation), await world.ask({ ask: "last_message", conversation })];
}

it("starts tasks once a default model is chosen, in a project from before that", async () => {
	world = await startWorld();
	assert.deepEqual((await endOf("c1"))[0], { ok: "error" });

	await chooseModel(world, ["Done"]);

	assert.deepEqual(await endOf("c2"), [{ ok: "finished" }, { ok: "Done" }]);
});

it("uses the project's own model, or the default once that is gone", async () => {
	world = await startWorld();
	const old = await chooseModel(world, ["Old"], "Old");
	assert.deepEqual(await endOf("c1"), [{ ok: "finished" }, { ok: "Old" }]);
	await chooseModel(world, ["New"], "New");
	assert.deepEqual(await endOf("c2"), [{ ok: "finished" }, { ok: "Old" }]);

	const things = await thingsStore(world.server.host, context);
	await things.remove({ workspace: things.pi, thing: old }, context);

	assert.deepEqual(await endOf("c3"), [{ ok: "finished" }, { ok: "New" }]);
});

it("uses the owner's project, but no nested or archived one", async () => {
	world = await startWorld(["One", "Two"]);
	const mine = await makeProject("Hexrepo");
	const nested = await makeProject("aipet", mine);
	const archived = await makeProject("aipet");
	const things = await thingsStore(world.server.host, context);
	await things.setArchived({ workspace: archived, parent: things.pi, archived: true }, context);

	await world.ask(start("c1"));
	await world.ask(start("c2", "Go", "aipet"));

	assert.equal((await projectOf("c1")).id, mine);
	const made = await projectOf("c2");
	assert.ok(made.isBelowPi && ![nested, archived].includes(made.id));
});

it("refuses a question it can't read", async () => {
	world = await startWorld();
	const bad = ["status", null, { ask: "delete", conversation: "c1" }, { ask: "send", conversation: "c1" }];

	for (const question of bad) assert.deepEqual(await world.ask(question), { error: "failed" });
	assert.deepEqual(await world.ask(send("Hi")), { error: "not_found" });
});

it("renames a session, unless it is gone", async () => {
	world = await startWorld(["Done."]);
	await world.ask(start("c1"));
	await world.ended("c1");
	const { session } = await stored();

	assert.deepEqual(await world.ask({ ask: "rename", conversation: "c1", title: "HEX-7 - Footer" }), { ok: null });

	const { name } = await world.root(async (ctx) => {
		const place = await ctx.get(Workspace, { workspace: session });
		return until(place.info, () => true, ctx);
	});
	assert.equal(name, "HEX-7 - Footer");
	assert.deepEqual(await world.ask({ ask: "rename", conversation: "c2", title: "Any" }), { error: "not_found" });
});
