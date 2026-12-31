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
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { callAnswer, callsAnswer, thingsStore } from "@earendil-works/pi-roam/v1/testing";
import { ConversationStore, type Row } from "../store.ts";
import { automations, eventually, startWorld, type World } from "./world.ts";

let world: World;
afterEach(() => world.close());

const start = (conversation: string, text = "Fix the footer") => ({
	ask: "start",
	conversation,
	folder: join(world.folder, conversation),
	text,
	title: "Footer",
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
	await things.setArchived({ workspace: session, parent: things.pi, archived: true }, context);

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
