import assert from "node:assert/strict";
import { once } from "node:events";
import { get, type IncomingMessage } from "node:http";
import { join } from "node:path";
import { afterEach, it } from "node:test";
import { fileURLToPath } from "node:url";
import {
	type Ctx,
	BACKGROUND_CONTEXT as context,
	type PiRoamPrincipal,
	RequestInbox,
} from "@earendil-works/pi-roam/v1";
import { owner, person, refused } from "@earendil-works/pi-roam/v1/testing";
import { BoardKind, TaskBoard } from "../contract.ts";
import { runPass } from "../pass.ts";
import { sessionFor } from "../sessions.ts";
import { boardIn, piOf, startWorld, type World } from "./world.ts";

let world: World;
afterEach(() => world.close());

/** Not `fetch`, which replaces a browser's own headers. */
async function visit(url: string, headers: Record<string, string>) {
	const [response] = (await once(get(url, { headers }), "response")) as [IncomingMessage];
	response.resume();
	return { status: response.statusCode, headers: response.headers };
}

it("opens the session behind a link, although a browser sends no sign-in with it", async () => {
	world = await startWorld(["One"]);
	await world.ask({
		ask: "start",
		conversation: "c1",
		folder: join(world.folder, "c1"),
		text: "Go",
		title: "Footer",
		project: "Hexrepo",
	});
	const origin = `http://127.0.0.1:${world.server.port}`;
	const open = (path: string, from = "cross-site") =>
		visit(origin + path, { "sec-fetch-site": from, "sec-fetch-mode": "navigate", "sec-fetch-dest": "document" });
	const link = "/x/hexrepo.agent-tasks/session";

	// From Notion, and from the task board
	for (const from of ["cross-site", "same-origin"]) {
		const found = await open(`${link}/c1`, from);
		assert.equal(found.status, 302);
		assert.match(found.headers.location!, /^\/at\/w\/[\w-]+\?app=pi\.coding\.app$/);
		// Pi Roam's own page, which signs the browser in
		assert.equal((await open(found.headers.location!, from)).status, 200);
	}
	assert.equal((await open(`${link}/c2`)).status, 404);
});

it("takes a task from To Do to Done with the real rules", async () => {
	world = await startWorld(["Which footer?", "Done, blue."]);
	const logged: string[] = [];
	const openhands = fileURLToPath(new URL("../../../openhands", import.meta.url));
	const rules = fileURLToPath(new URL("rules.py", import.meta.url));
	const command = ["uv", "run", "--frozen", "--project", openhands, "python", rules, openhands, world.folder];
	const options = { answer: world.ask, log: (line: string) => logged.push(line) };

	assert.equal(await runPass(command, options, new AbortController().signal), 0, logged.join("\n"));
	const me = await owner(world.server, context);
	const inbox = (ctx: Ctx<PiRoamPrincipal>) => ctx.get(RequestInbox, {}).then((inbox) => inbox.count({}, ctx));
	assert.equal(await world.server.host.root(inbox, context, { principal: me }), 2); // A question and a review
});

it("keeps one board, at the same address, after a restart", async () => {
	world = await startWorld();
	const before = await world.root(boardIn);

	world = await world.restart();

	assert.equal(await world.root(boardIn), before);
});

it("shows the board to the owner only", async () => {
	world = await startWorld(["One"]);
	await world.ask({
		ask: "start",
		conversation: "c1",
		folder: join(world.folder, "c1"),
		text: "Go",
		title: "Footer",
		project: "Hexrepo",
	});
	const session = await world.root((ctx) => sessionFor("c1", ctx));
	const guest = await person(world.server, { name: "Guest" }, context);
	const agent = { kind: "worker", session: session! } as const;
	const thing = await world.root(boardIn);
	const open = (principal: PiRoamPrincipal) =>
		world.server.host.root(
			async (ctx) => void (await ctx.get(BoardKind.contract, { workspace: await piOf(ctx), thing })),
			context,
			{ principal },
		);
	const list = async (principal: PiRoamPrincipal) =>
		world.server.host.root(
			async (ctx) => (await ctx.get(TaskBoard, {})).ask({ request: { do: "list" } }, ctx),
			context,
			{ principal },
		);

	// There is no program for the rules here, and that is what the owner hears
	const answer = await list(await owner(world.server, context));
	assert.deepEqual(Object.keys(answer as object), ["error", "message"]);
	await open(await owner(world.server, context));
	await refused(open(guest), "forbidden");
	await refused(open(agent), "forbidden");
	await refused(list(guest), "forbidden");
	await refused(list(agent), "forbidden");
	await refused(
		world.root(async (ctx) => (await ctx.get(TaskBoard, {})).ask({ request: { do: "list" } }, ctx)),
		"forbidden",
	);
});
