import assert from "node:assert/strict";
import { join } from "node:path";
import { after, before, it } from "node:test";
import {
	BACKGROUND_CONTEXT as context,
	type PiRoamPrincipal,
	type SessionId,
	until,
	Workspace,
	type WorkspaceId,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Things } from "@earendil-works/pi-roam/v1/server";
import { SessionControl } from "@earendil-works/pi-roam/v1/sessions";
import { owner, type PagePerson, person, refused } from "@earendil-works/pi-roam/v1/testing";
import { SessionForks, SessionHistory } from "../contract.ts";
import { type Copy, type Forked, forkSession } from "../forks.ts";
import { agentOf } from "../session-runs.ts";
import { sessionFor } from "../sessions.ts";
import { startWorld, type World } from "./world.ts";

let world: World;
/** With two answers, "One" and "Two". */
let session: SessionId;
before(async () => {
	world = await startWorld(["One", "Two"]);
	const folder = join(world.folder, "c1");
	const words = { text: "Remember APPLE", title: "Footer", project: "Hexrepo" };
	await world.ask({ ask: "start", conversation: "c1", folder, ...words });
	await world.ended("c1");
	await world.ask({ ask: "send", conversation: "c1", text: "Remember PEAR" });
	await world.ended("c1");
	session = (await world.root((ctx) => sessionFor("c1", ctx)))!;
});
after(() => world?.close());

const answersIn = (session: SessionId) =>
	world.root(async (ctx) => {
		const control = await ctx.get(SessionControl, { session });
		return (await control.answer({ entries: 100 }, ctx)).answers;
	});
const textsIn = async (session: SessionId) => (await answersIn(session)).map(({ text }) => text);

const infoOf = (session: SessionId) =>
	world.root(async (ctx) => {
		const place = await ctx.get(Workspace, { workspace: session });
		const info = await until(place.info, () => true, ctx);
		assert.ok(info.present);
		return info;
	});

const settingsOf = (session: SessionId) =>
	world.root(async (ctx) => {
		const agent = await agentOf(session, ctx);
		return { model: await until(agent.model, () => true, ctx), place: await until(agent.location, () => true, ctx) };
	});

async function fork(from: SessionId, answeredAt: number, by?: PagePerson, copy?: Copy): Promise<Forked> {
	const principal = by ?? (await owner(world.server, context));
	return world.server.host.root(
		(asker) => world.root((ctx) => forkSession({ session: from, answeredAt }, asker, ctx, copy)),
		context,
		{ principal },
	);
}

function sessionIn(forked: Forked): SessionId {
	assert.ok("session" in forked, JSON.stringify(forked));
	return forked.session;
}

const setPrivate = (isPrivate: boolean) =>
	world.root(async (ctx) => {
		const place = withTicks(await ctx.get(Workspace, { workspace: session }), "share")!;
		await place.setPrivate({ private: isPrivate }, ctx);
	});

it("forks a private session from an earlier answer, with its project, model and folder", async () => {
	await setPrivate(true);
	const [first] = await answersIn(session);

	const forked = sessionIn(await fork(session, first!.at));

	assert.deepEqual(await textsIn(forked), ["One"]);
	const [from, to] = [await infoOf(session), await infoOf(forked)];
	assert.deepEqual([to.name, to.parent, to.private], [`${from.name} (fork)`, from.parent, true]);
	assert.deepEqual(await settingsOf(forked), await settingsOf(session));
	// It isn't the task's session, so the task goes on in the original
	assert.equal(await world.root((ctx) => sessionFor("c1", ctx)), session);
	assert.deepEqual(await textsIn(session), ["One", "Two"]);
});

it("refuses an answer that isn't there, and a person who can't read the session", async () => {
	const [first] = await answersIn(session);
	const stranger = await person(world.server, { name: "Sam" }, context);

	assert.deepEqual(await fork(session, 1), { error: "not_found" });
	assert.deepEqual(await fork(session, first!.at, stranger), { error: "not_found" });
	const { parent } = await infoOf(session);
	assert.deepEqual(await fork(parent as string as SessionId, first!.at), { error: "not_found" });
});

it("lets another person fork only what they can read, where they may start sessions", async () => {
	const [first] = await answersIn(session);
	const { parent } = await infoOf(session);
	const reader = await person(world.server, { name: "Ann", in: [parent!], role: "viewer" }, context);
	const invited = await person(world.server, { name: "Bo", in: [session as string as WorkspaceId] }, context);
	const editor = await person(world.server, { name: "Cy", in: [parent!], role: "editor" }, context);

	await setPrivate(true);
	assert.deepEqual(await fork(session, first!.at, editor), { error: "not_found" });
	await setPrivate(false);
	assert.deepEqual(await fork(session, first!.at, reader), { error: "not_allowed" });
	assert.deepEqual(await fork(session, first!.at, invited), { error: "not_allowed" });
	const forked = sessionIn(await fork(session, first!.at, editor));
	assert.deepEqual(await textsIn(forked), ["One"]);
	assert.deepEqual(await settingsOf(forked), await settingsOf(session));
	// Someone may have been shut out of the original, and the fork doesn't know
	assert.equal((await infoOf(forked)).private, true);
	assert.deepEqual(await fork(forked, first!.at, reader), { error: "not_found" });
});

it("runs one fork at a time for each person", async () => {
	const me = await owner(world.server, context);
	const [first] = await answersIn(session);
	const press = () =>
		world.server.host.root(
			async (ctx) => (await ctx.get(SessionForks, {})).fork({ session, answeredAt: first!.at }, ctx),
			context,
			{ principal: me },
		);

	const results = await Promise.all([press(), press()]);

	assert.equal(results.filter((result) => "session" in result).length, 1);
	assert.deepEqual(
		results.filter((result) => "error" in result),
		[{ error: "busy" }],
	);
	sessionIn(await press());
});

it("lets no agent fork, and no person or agent read a history directly", async () => {
	const guest = await person(world.server, { name: "Guest" }, context);
	const agent = { kind: "worker", session } as const;
	const me = await owner(world.server, context);
	const as = (principal: PiRoamPrincipal, contract: "forks" | "history") =>
		world.server.host.root(
			async (ctx) => {
				if (contract === "forks") return (await ctx.get(SessionForks, {})).fork({ session, answeredAt: 1 }, ctx);
				return (await ctx.get(SessionHistory, { session })).findAnswer({ answeredAt: 1 }, ctx);
			},
			context,
			{ principal },
		);

	assert.deepEqual(await as(me, "forks"), { error: "not_found" });
	assert.deepEqual(await as(guest, "forks"), { error: "not_found" });
	await refused(as(agent, "forks"), "forbidden");
	for (const principal of [me, guest, agent]) await refused(as(principal, "history"), "forbidden");
});

it("archives the new session when the history can't be copied", async () => {
	const [first] = await answersIn(session);
	let made: SessionId | undefined;

	const forked = await fork(session, first!.at, undefined, async (_from, to) => {
		made = to;
		throw new Error("No space left");
	});

	assert.deepEqual(forked, { error: "failed" });
	const [found] = await world.root(async (ctx) =>
		(await ctx.get(Things, {})).archivedOf({ workspaces: [made!] }, ctx),
	);
	assert.equal(found?.archived, true);
});
