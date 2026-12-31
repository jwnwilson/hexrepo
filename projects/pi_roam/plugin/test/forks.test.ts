import assert from "node:assert/strict";
import { join } from "node:path";
import { after, before, it } from "node:test";
import {
	BACKGROUND_CONTEXT as context,
	type PersonId,
	type PiRoamPrincipal,
	type SessionId,
	until,
	Workspace,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Things } from "@earendil-works/pi-roam/v1/server";
import { SessionControl } from "@earendil-works/pi-roam/v1/sessions";
import { owner, person, refused } from "@earendil-works/pi-roam/v1/testing";
import { SessionForks, SessionHistory } from "../contract.ts";
import { type Copy, type Forked, forkSession } from "../forks.ts";
import { agentOf, sessionFor } from "../sessions.ts";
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

const ownerId = async () => (await owner(world.server, context)).person;

async function fork(from: SessionId, answeredAt: number, by?: PersonId, copy?: Copy): Promise<Forked> {
	const who = by ?? (await ownerId());
	return world.root((ctx) => forkSession({ session: from, answeredAt }, who, ctx, copy));
}

function sessionIn(forked: Forked): SessionId {
	assert.ok("session" in forked, JSON.stringify(forked));
	return forked.session;
}

it("forks a private session from an earlier answer, with its project, model and folder", async () => {
	await world.root(async (ctx) => {
		const place = withTicks(await ctx.get(Workspace, { workspace: session }), "share")!;
		await place.setPrivate({ private: true }, ctx);
	});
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
	assert.deepEqual(await fork(session, first!.at, stranger.person), { error: "not_found" });
	const { parent } = await infoOf(session);
	assert.deepEqual(await fork(parent as string as SessionId, first!.at), { error: "not_found" });
});

it("lets nobody but the owner fork, and no person or agent read a history directly", async () => {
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
	for (const principal of [guest, agent]) await refused(as(principal, "forks"), "forbidden");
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
