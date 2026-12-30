import assert from "node:assert/strict";
import { once } from "node:events";
import { get, type IncomingMessage } from "node:http";
import { join } from "node:path";
import { afterEach, it } from "node:test";
import { fileURLToPath } from "node:url";
import { BACKGROUND_CONTEXT as context, type PiRoamPrincipal } from "@earendil-works/pi-roam/v1";
import { owner, person, refused } from "@earendil-works/pi-roam/v1/testing";
import { TaskBoard } from "../contract.ts";
import { runPass } from "../pass.ts";
import { sessionFor } from "../sessions.ts";
import { startWorld, type World } from "./world.ts";

let world: World;
afterEach(() => world.close());

/** Not `fetch`, which replaces a browser's own headers. */
async function visit(url: string, headers: Record<string, string>) {
	const [response] = (await once(get(url, { headers }), "response")) as [IncomingMessage];
	response.resume();
	return { status: response.statusCode, headers: response.headers };
}

it("opens the session behind a link, for people who are signed in", async () => {
	world = await startWorld(["One"]);
	await world.ask({ ask: "start", conversation: "c1", folder: join(world.folder, "c1"), text: "Go", title: "Footer" });
	const token = world.server.token(await owner(world.server, context));
	const open = (conversation: string, headers: Record<string, string>) =>
		visit(`http://127.0.0.1:${world.server.port}/x/hexrepo.agent-tasks/session/${conversation}`, headers);
	// As a browser that follows a link from Notion
	const signedIn = {
		authorization: `Bearer ${token}`,
		"sec-fetch-site": "cross-site",
		"sec-fetch-mode": "navigate",
		"sec-fetch-dest": "document",
	};

	const found = await open("c1", signedIn);
	assert.equal(found.status, 302);
	assert.match(found.headers.location!, /^\/at\/w\/[\w-]+\?app=pi\.coding\.app$/);
	assert.equal((await open("c2", signedIn)).status, 404);
	assert.equal((await open("c1", {})).status, 401);
});

it("takes a task from To Do to Done with the real rules", async () => {
	world = await startWorld(["Which footer?", "Done, blue."]);
	const logged: string[] = [];
	const openhands = fileURLToPath(new URL("../../../openhands", import.meta.url));
	const rules = fileURLToPath(new URL("rules.py", import.meta.url));
	const command = ["uv", "run", "--frozen", "--project", openhands, "python", rules, openhands, world.folder];
	const options = { answer: world.ask, log: (line: string) => logged.push(line) };

	assert.equal(await runPass(command, options, new AbortController().signal), 0, logged.join("\n"));
});

it("shows the board to the owner only", async () => {
	world = await startWorld(["One"]);
	await world.ask({ ask: "start", conversation: "c1", folder: join(world.folder, "c1"), text: "Go", title: "Footer" });
	const session = await world.root((ctx) => sessionFor("c1", ctx));
	const guest = await person(world.server, { name: "Guest" }, context);
	const agent = { kind: "worker", session: session! } as const;
	const list = async (principal: PiRoamPrincipal) =>
		world.server.host.root(
			async (ctx) => (await ctx.get(TaskBoard, {})).ask({ request: { do: "list" } }, ctx),
			context,
			{ principal },
		);

	// There is no program for the rules here, and that is what the owner hears
	const answer = await list(await owner(world.server, context));
	assert.deepEqual(Object.keys(answer as object), ["error", "message"]);
	await refused(list(guest), "forbidden");
	await refused(list(agent), "forbidden");
	await refused(
		world.root(async (ctx) => (await ctx.get(TaskBoard, {})).ask({ request: { do: "list" } }, ctx)),
		"forbidden",
	);
});
