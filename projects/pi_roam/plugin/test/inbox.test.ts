import assert from "node:assert/strict";
import { join } from "node:path";
import { afterEach, it } from "node:test";
import {
	BACKGROUND_CONTEXT as context,
	Request,
	RequestInbox,
	type SessionId,
	until,
	Workspace,
	type WorkspaceId,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { People } from "@earendil-works/pi-roam/v1/server";
import { owner, person, within } from "@earendil-works/pi-roam/v1/testing";
import { sessionFor } from "../sessions.ts";
import { startWorld, type World } from "./world.ts";

let world: World;
afterEach(() => world.close());

const LINKS = { task: "https://www.notion.so/p1", pull: "https://github.com/me/hexrepo/pull/9" };
const notify = (owners: string, conversation = "c1") =>
	world.ask({ ask: "notify", conversation, title: "Footer needs your answer", text: "Which one?", owners, ...LINKS });

async function startTask(): Promise<{ session: SessionId; project: WorkspaceId }> {
	world = await startWorld(["Which one?"]);
	const words = { text: "Go", title: "Footer", project: "Hexrepo" };
	await world.ask({ ask: "start", conversation: "c1", folder: join(world.folder, "c1"), ...words });
	await world.ended("c1");
	return world.root(async (ctx) => {
		const session = (await sessionFor("c1", ctx))!;
		const { info } = await ctx.get(Workspace, { workspace: session });
		return { session, project: (await until(info, () => true, within("the session", ctx))).parent! };
	});
}

type Who = Awaited<ReturnType<typeof owner>>;
const inboxOf = (who: Who) =>
	world.server.host.root(
		async (ctx) => (await (await ctx.get(RequestInbox, {})).actionablePage({ limit: 10 }, ctx)).rows,
		context,
		{ principal: who },
	);
const ownerName = () =>
	world.root(async (ctx) => {
		const { name } = await (await ctx.get(People, {})).owner({}, ctx);
		return name;
	});

it("tells the owner of a task, and nobody else", async () => {
	const { session, project } = await startTask();
	const ana = await person(world.server, { name: "Aná", in: [project], role: "participant" }, context);
	const ben = await person(world.server, { name: "Ben", in: [project], role: "participant" }, context);

	assert.deepEqual(await notify(" ANA\u0301 "), { ok: null });

	const [row, ...others] = await inboxOf(ana);
	assert.equal(others.length, 0);
	assert.equal(row?.description, "Footer needs your answer");
	assert.equal(row?.why, "Which one?");
	assert.deepEqual(row?.input, { title: "Footer needs your answer", ...LINKS, session, missed: "" });
	assert.deepEqual(await inboxOf(ben), []);
	assert.deepEqual(await inboxOf(await owner(world.server, context)), []);
});

it("tells Pi Roam's owner if the task has no owner, or one who can't be reached", async () => {
	await startTask();
	const stranger = await person(world.server, { name: "Kim" }, context);
	const me = await owner(world.server, context);

	await notify("");
	await notify("Kim\nNobody here");
	await notify(await ownerName());
	await notify(`${await ownerName()}\nKim`);
	await notify("", "gone");

	assert.deepEqual(await inboxOf(stranger), []);
	const missed = (await inboxOf(me)).map(({ input }) => (input as { missed: string }).missed);
	assert.deepEqual(missed, ["", "Kim", "", "Kim, Nobody here", ""]);
});

it("starts no turn when a message is marked as done", async () => {
	await startTask();
	const me = await owner(world.server, context);
	await notify("");
	const [row] = await inboxOf(me);

	await world.server.host.root(
		async (ctx) => {
			const request = withTicks(await ctx.get(Request, { request: row!.request }), "respond");
			await request!.answer({ answer: {} }, ctx);
		},
		context,
		{ principal: me },
	);

	assert.deepEqual(await inboxOf(me), []);
	assert.deepEqual(await world.ask({ ask: "status", conversation: "c1" }), { ok: "finished" });
	assert.deepEqual(await world.ask({ ask: "last_message", conversation: "c1" }), { ok: "Which one?" });
});
