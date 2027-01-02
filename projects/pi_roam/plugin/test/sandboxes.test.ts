// The sandboxes against a real Pi Roam, with several people. `machines/` stands in for SSH. The clock is `at`, and the
// plugin's own timer only looks once, at the start.
import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, stat, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, afterEach, before, beforeEach, it, mock } from "node:test";
import { fileURLToPath } from "node:url";
import {
	admin,
	type Context,
	type Ctx,
	BACKGROUND_CONTEXT as context,
	editor,
	idOf,
	type PiRoamPrincipal,
	participant,
	type Reference,
	sessionOf,
	type ThingId,
	ThingsList,
	until,
	uuidv7,
	viewer,
	Workspace,
	type WorkspaceId,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Project } from "@earendil-works/pi-roam/v1/coding";
import { type MachineId, ThisDevice } from "@earendil-works/pi-roam/v1/environments";
import type { ConversationKey, ModelChoice } from "@earendil-works/pi-roam/v1/harness";
import { makeThing, makeWorkspace, OneThing, Things } from "@earendil-works/pi-roam/v1/server";
import { AgentConversation, AgentKind, SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import { SshHost } from "@earendil-works/pi-roam/v1/ssh";
import {
	callAnswer,
	ids,
	owner,
	type PagePerson,
	person,
	refused,
	TEST_MODEL_PROVIDER,
	testServer,
	thingsStore,
	within,
} from "@earendil-works/pi-roam/v1/testing";
import type { ConversationView } from "@earendil-works/pi-roam/v1/web";
import { type PoolSettings, type Sandbox, SandboxesKind, SandboxesKindV2, SandboxesKindV3 } from "../contract.ts";
import { QUIET_MS } from "../occupancy.ts";
import { Sandboxes } from "../sandboxes.ts";
import { sessionFor } from "../sessions.ts";
import { ConversationStore, SandboxStore } from "../store.ts";
import { RUN, type RunCommand } from "./machines/server.ts";
import { StandInManager } from "./stand-in-manager.ts";
import { chooseModel, eventually, installed, piOf, type World, worldOn } from "./world.ts";

const MACHINES = fileURLToPath(new URL("machines", import.meta.url));
const CLEAN = "/opt/sandbox/bin/clean";
const SECOND = 1000;
const LOOK = 30 * SECOND;
/** When the test began. */
let T0: number;
const BY = { kind: "manual" } as const;
const SETTINGS: PoolSettings = { number: 2, memoryGb: 4, cpus: 4 };

const manager = new StandInManager();
let world: World;
/** Where the sandboxes are. */
let top: WorkspaceId;
/** A project that friends are invited to. */
let shared: WorkspaceId;
let item: ThingId;
let boss: PagePerson;
/** What the machines ran, but not the looks. */
let cleans: { readonly machine: string; readonly name: string }[];
let lost: ReadonlySet<string>;
/** What `clean --check` answers. */
let check: number;
/** What `clean` does. */
let clean: (signal: AbortSignal, machine: string) => Promise<number>;

const run: RunCommand = async (machine, [program, ...args], signal) => {
	if (lost.has(machine)) throw new Error("connect sandbox-0.sandbox: refused");
	if (program !== CLEAN) return 0;
	if (args[0] === "--check") return check;
	cleans = [...cleans, { machine, name: args.join(" ") }];
	return clean(signal, machine);
};

/** The plugin, with a timer that never gets to its second look. */
async function withoutTimer(): Promise<string> {
	const folder = await installed();
	const file = join(folder, "server.ts");
	const source = await readFile(file, "utf8");
	const changed = source.replace("const LOOK_EVERY_MS = 30_000;", "const LOOK_EVERY_MS = 3_600_000;");
	assert.notEqual(changed, source);
	await writeFile(file, changed);
	return folder;
}

const statusFile = () => join(world.server.home, ".local/state/sandboxes/status.json");
const status = async () =>
	JSON.parse(await readFile(statusFile(), "utf8")).sandboxes as { name: string; state: string; publicKey: string }[];
const states = async () => Object.fromEntries((await status()).map(({ name, state }) => [name, state]));

process.env.PREVIEW_DOMAIN = "example.com";
before(() => manager.start());
after(() => manager.stop());
beforeEach(async () => {
	T0 = Date.now();
	Object.assign(manager, { settings: SETTINGS, memory: new Map(), changes: [], isDown: false, isHalfDone: false });
	cleans = [];
	lost = new Set();
	check = 0;
	clean = async () => 0;
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = run;
	const server = await testServer({ plugins: [await withoutTimer(), MACHINES, TEST_MODEL_PROVIDER] }, context);
	world = worldOn(server, await mkdtemp(join(tmpdir(), "sandboxes-")));
	// The timer's own look
	await eventually(async () => assert.deepEqual(await status(), []));
	boss = await owner(server, context);
	top = await world.root(piOf);
	shared = await project("aipet", top);
	item = await makeItem(top, boss);
});
afterEach(() => world.close());

const project = (name: string, workspace: WorkspaceId) =>
	world.root(async (ctx) => {
		const input = { folder: world.folder };
		const made = await makeWorkspace(await ctx.get(Things, {}), Project, { workspace, name, by: BY, input }, ctx);
		return made.workspace;
	});

/** As this person makes it themselves. */
async function makeItem(workspace: WorkspaceId, principal: PagePerson): Promise<ThingId> {
	const thing = await world.server.host.root(
		async (ctx) => {
			const place = withTicks(await ctx.get(Workspace, { workspace }), "make");
			assert.ok(place);
			const made = await place.makeThing({ kind: SandboxesKind.name, name: "Sandboxes", input: {} }, ctx);
			return made.thing;
		},
		context,
		{ principal },
	);
	// The plugin remembers who made it a moment later
	await eventually(() =>
		world.root(async (ctx) => {
			const { makers } = await ctx.get(SandboxStore, {});
			assert.equal((await makers.one.page({ thing }, 1, ctx)).items.length, 1);
		}),
	);
	return thing;
}

const machine = (host: string, workspace = top) =>
	world.root(async (ctx) => {
		const input = { address: { host, port: 2222, user: "pi" }, hostKeys: [], signIn: { kind: "system" as const } };
		const { thing } = await makeThing(
			await ctx.get(Things, {}),
			SshHost,
			{ workspace, name: host, by: BY, input },
			ctx,
		);
		return thing as string as MachineId;
	});

const session = (on: MachineId | undefined, name = "Fix it", workspace = shared, model: ModelChoice | null = null) =>
	world.root(async (ctx) => {
		const location =
			on === undefined ? undefined : { kind: "folder" as const, location: { machine: on, folder: world.folder } };
		const input = { ...(location === undefined ? {} : { location }), model };
		const things = await ctx.get(Things, {});
		return (await makeWorkspace(things, SessionWorkspace, { workspace, name, by: BY, input }, ctx)).workspace;
	});

const archive = async (workspace: WorkspaceId, archived = true, parent = shared) => {
	const things = await thingsStore(world.server.host, context);
	await things.setArchived({ workspace, parent, archived }, context);
};

/** One look, `at` milliseconds after the start. */
const look = (at: number) =>
	world.root(async (ctx) => void (await (await ctx.get(Sandboxes, {})).look({ now: T0 + at }, ctx)));

/** What a person reads of the item. */
const read = (principal: PiRoamPrincipal, workspace: WorkspaceId, thing = item) =>
	world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKind.contract, { workspace, thing: thing as never });
			const reader = withTicks(held, "read");
			assert.ok(reader);
			return until(reader.sandboxes, () => true, ctx);
		},
		context,
		{ principal },
	);

const namesIn = (sandbox?: Sandbox) => sandbox?.sessions.map(({ name }) => name);

const waitingFor = (principal: PiRoamPrincipal, workspace: WorkspaceId) =>
	world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKind.contract, { workspace, thing: item as never });
			return until(withTicks(held, "read")!.waiting, () => true, ctx);
		},
		context,
		{ principal },
	);

/** Uses the owner's buttons, as this person. */
const manage = <T>(
	principal: PiRoamPrincipal,
	act: (held: NonNullable<Awaited<ReturnType<typeof managed>>>, ctx: Ctx<PiRoamPrincipal>) => Promise<T>,
) =>
	world.server.host.root(
		async (ctx) => {
			const held = await managed(ctx);
			assert.ok(held);
			return act(held, ctx);
		},
		context,
		{ principal },
	);
const managed = async (ctx: Ctx<PiRoamPrincipal>) =>
	withTicks(await ctx.get(SandboxesKind.contract, { workspace: top, thing: item as never }), "manage");
const configure = (change: Partial<PoolSettings>, principal: PiRoamPrincipal = boss) =>
	manage(principal, (held, ctx) => held.configure({ ...SETTINGS, ...change }, ctx));
const restart = (name: string, principal: PiRoamPrincipal = boss) =>
	manage(principal, (held, ctx) => held.restart({ name }, ctx));
const poolFor = (principal: PiRoamPrincipal, workspace = top) =>
	world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKind.contract, { workspace, thing: item as never });
			return until(withTicks(held, "read")!.pool, () => true, ctx);
		},
		context,
		{ principal },
	);
const restarting = (principal: PiRoamPrincipal = boss) =>
	world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKind.contract, { workspace: top, thing: item as never });
			return until(withTicks(held, "read")!.restarting, () => true, ctx);
		},
		context,
		{ principal },
	);

/** Presses Free it, as this person. */
const free = (principal: PiRoamPrincipal, name: string, used: WorkspaceId, workspace = top) =>
	world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKind.contract, { workspace, thing: item as never });
			return withTicks(held, "manage")?.free({ name, session: used }, ctx);
		},
		context,
		{ principal },
	);

async function agentOf(workspace: WorkspaceId, ctx: Ctx<PiRoamPrincipal>) {
	const { list } = await ctx.get(ThingsList, { workspace, kind: AgentKind.name, from: "" });
	const { rows } = await until(list, ({ rows }) => rows.length > 0, ctx);
	return ctx.get(AgentKind.contract, { workspace, thing: idOf(AgentKind, rows[0]!)! });
}

/** Uses the sandbox, archives the session, and waits until it is due. The next look cleans it. */
async function due(on: MachineId, name = "Fix it"): Promise<WorkspaceId> {
	const used = await session(on, name);
	await look(0);
	await archive(used);
	await look(LOOK);
	return used;
}
const DUE = LOOK + QUIET_MS;

/** Looks every 30 seconds from `at`, until they are in these states. */
async function looksUntil(at: number, expected: Record<string, string>): Promise<number> {
	let now = at;
	await eventually(async () => {
		now += LOOK;
		await look(now);
		assert.deepEqual(await states(), expected);
	});
	return now;
}

it("finds the sandboxes by their address", async () => {
	manager.settings = { ...SETTINGS, number: 13 };
	for (const host of ["sandbox-0.sandbox", "sandbox-12.sandbox"]) await machine(host);
	for (const host of [
		"sandbox-01.sandbox",
		"sandbox-1.sandbox.example.com",
		"a-sandbox-1.sandbox",
		"sandbox-x.sandbox",
	])
		await machine(host);
	// In a project below, where a friend may have added it
	await machine("sandbox-7.sandbox", shared);

	await look(0);

	assert.deepEqual(await read(boss, top), [
		{ name: "sandbox-0", state: "free", address: "https://sandbox-pi-1.example.com", sessions: [] },
		{ name: "sandbox-12", state: "free", address: "https://sandbox-pi-13.example.com", sessions: [] },
	]);
});

it("counts every agent of a session", async () => {
	manager.settings = { ...SETTINGS, number: 4 };
	const [own, second, helper] = [
		await machine("sandbox-0.sandbox"),
		await machine("sandbox-1.sandbox"),
		await machine("sandbox-2.sandbox"),
	];
	await machine("sandbox-3.sandbox");
	const id = await session(own);
	await world.root(async (ctx) => {
		const agent = await agentOf(id, ctx);
		const at = (on: MachineId) => ({ machine: on, folder: world.folder });
		await withTicks(agent, "configure")!.moveLocation(
			{ conversation: "1" as ConversationKey, location: at(own) },
			ctx,
		);
		const spawner = withTicks(agent, "spawn")!;
		await spawner.addAgent({ conversation: "2" as ConversationKey, name: "Second", location: at(second) }, ctx);
		await spawner.addAgent({ conversation: "3" as ConversationKey, name: "Helper", location: at(helper) }, ctx);
	});

	await look(0);

	assert.deepEqual(await states(), {
		"sandbox-0": "in_use",
		"sandbox-1": "in_use",
		"sandbox-2": "in_use",
		"sandbox-3": "free",
	});
});

it("looks inside projects in other projects too", async () => {
	const on = await machine("sandbox-0.sandbox");
	const nested = await project("Sam's", shared);
	await session(on, "Deep", await project("Deeper", nested));

	await look(0);

	const [found] = await read(boss, top);
	assert.deepEqual([found?.state, namesIn(found)], ["in_use", ["Deep"]]);
});

it("shows a session's name only to people who can see the session", async () => {
	const friend = await person(world.server, { name: "Sam", in: [shared], role: viewer }, context);
	const on = await machine("sandbox-0.sandbox");
	await session(on, "Seen");
	const secret = await session(on, "Secret");
	await (await thingsStore(world.server.host, context)).setPrivate({ workspace: secret, private: true }, context);
	await look(0);

	const [mine] = await read(friend, shared);
	assert.deepEqual([mine?.state, namesIn(mine)], ["in_use", ["Seen"]]);
	const stranger = await person(world.server, { name: "Kim" }, context);
	await refused(read(stranger, shared), "forbidden");
});

it("a friend can read the item, but not make, move, rename or delete one", async () => {
	const friend = await person(world.server, { name: "Sam", in: [shared], role: editor }, context);
	assert.deepEqual(await read(friend, shared), []);
	const as = <T>(workspace: WorkspaceId, act: (place: Reference<typeof Workspace>, ctx: Context) => Promise<T>) =>
		world.server.host.root(async (ctx) => act(await ctx.get(Workspace, { workspace }), ctx), context, {
			principal: friend,
		});
	const made = { kind: SandboxesKind.name, name: "Mine", input: {} };

	// At the top, where it lives, Pi Roam gives them no way to do any of it
	assert.equal(await as(top, async (place) => withTicks(place, "make") ?? withTicks(place, "move")), undefined);
	await refused(
		as(shared, async (place, ctx) => withTicks(place, "make")!.makeThing(made, ctx)),
		"forbidden",
	);
	// Nothing done from Friends reaches it either
	await refused(
		as(shared, async (place, ctx) => withTicks(place, "move")!.removeThing({ thing: item }, ctx)),
		"invalid",
	);
	await refused(
		as(shared, async (place, ctx) => withTicks(place, "move")!.moveThing({ thing: item, from: top }, ctx)),
		"invalid",
	);
	const renamed = { thing: item, name: "Mine" };
	await refused(
		as(shared, async (place, ctx) => withTicks(place, "rename")!.renameThing(renamed, ctx)),
		"invalid",
	);
	const home = await (await thingsStore(world.server.host, context)).placeOf(item, context);
	assert.equal(home?.workspace, top);
});

it("ignores an item that the owner didn't make", async () => {
	const things = await thingsStore(world.server.host, context);
	const friend = await person(world.server, { name: "Sam", in: [top], role: admin }, context);
	const theirs = await makeItem(top, friend);
	// So that who made it is all that is wrong with it
	await things.unsetRole({ workspace: top, party: { kind: "person", person: friend.person } }, context);
	await things.remove({ workspace: top, thing: item }, context);
	await machine("sandbox-0.sandbox");

	await look(0);

	assert.deepEqual(await status(), []);
	assert.deepEqual(await read(boss, top, theirs), []);
});

it("ignores a friend's machine with the same address", async () => {
	const theirs = await machine("sandbox-0.sandbox", shared);
	await machine("sandbox-0.sandbox");
	await due(theirs);
	await look(DUE);
	assert.deepEqual(await states(), { "sandbox-0": "free" });
	assert.deepEqual(cleans, []);
});

it("ignores an item in a project where a friend can add machines", async () => {
	await machine("sandbox-0.sandbox");
	await person(world.server, { name: "Sam", in: [top], role: editor }, context);
	await look(0);
	assert.deepEqual(await status(), []);
});

it("isn't free until it answers again", async () => {
	const on = await machine("sandbox-0.sandbox");
	await due(on, "Fix: the footer!");
	await look(DUE);
	await eventually(async () => assert.deepEqual(cleans, [{ machine: on, name: "fix-the-footer" }]));

	lost = new Set([on]);
	for (const later of [1, 2, 3]) {
		await look(DUE + later * LOOK);
		assert.deepEqual(await states(), { "sandbox-0": "cleaning" });
	}
	lost = new Set();
	await looksUntil(DUE + 3 * LOOK, { "sandbox-0": "free" });
	assert.equal(cleans.length, 1);
});

it("cleans again if the sandbox isn't clean after its restart", async () => {
	const on = await machine("sandbox-0.sandbox");
	await due(on);
	check = 1;
	await look(DUE);
	let now = DUE;
	await eventually(async () => {
		now += LOOK;
		await look(now);
		assert.deepEqual(await states(), { "sandbox-0": "cleaning" });
		assert.ok(cleans.length > 1);
	});

	check = 0;
	await looksUntil(now, { "sandbox-0": "free" });
});

it("asks again just before it cleans", async () => {
	const on = await machine("sandbox-0.sandbox");
	const used = await due(on);
	// The look asks whether it can be reached after it read the sessions
	let isBack = false;
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = async (...asked) => {
		if (!isBack) await archive(used, false);
		isBack = true;
		return run(...asked);
	};

	await look(DUE);
	assert.deepEqual(await states(), { "sandbox-0": "cleaning" });
	const now = await looksUntil(DUE, { "sandbox-0": "in_use" });
	// And it has ten minutes again
	await archive(used);
	await look(now + LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
	assert.deepEqual(cleans, []);
});

it("stops a cleaning when a session comes back", async () => {
	const on = await machine("sandbox-0.sandbox");
	const used = await due(on);
	const stopped = Promise.withResolvers<void>();
	clean = (signal) =>
		new Promise((_, reject) => {
			signal.addEventListener("abort", () => {
				stopped.resolve();
				reject(signal.reason);
			});
		});
	await look(DUE);
	await eventually(async () => assert.equal(cleans.length, 1));

	await archive(used, false);
	await look(DUE + LOOK);

	await stopped.promise;
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
});

it("cleans one at a time, and never twice at once", async () => {
	const [slow, quick] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	// A second machine with the same address is the same sandbox
	await machine("sandbox-0.sandbox");
	const done = Promise.withResolvers<number>();
	clean = (_signal, on) => (on === slow ? done.promise : Promise.resolve(0));
	for (const on of [slow, quick]) await session(on);
	await look(0);
	const things = await thingsStore(world.server.host, context);
	for (const { workspace } of await things.children(shared, context)) await archive(workspace);
	await look(LOOK);

	await look(DUE);
	await eventually(async () => assert.equal(cleans.length, 2));
	// The slow one doesn't hold up the other
	let now = await looksUntil(DUE, { "sandbox-0": "cleaning", "sandbox-1": "free" });
	assert.deepEqual(cleans.map((one) => one.machine).sort(), [slow, quick].sort());
	done.resolve(1);
	// It failed, so it is tried again
	await eventually(async () => {
		now += LOOK;
		await look(now);
		assert.equal(cleans.length, 3);
	});
});

it("isn't held up by a sandbox that never answers", async (t) => {
	const stuck = await machine("sandbox-0.sandbox");
	await machine("sandbox-1.sandbox");
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = (on, ...rest) =>
		on === stuck ? new Promise(() => {}) : run(on, ...rest);
	// The limit for an answer, without its ten seconds
	const timeout = AbortSignal.timeout.bind(AbortSignal);
	const limits = mock.method(AbortSignal, "timeout", (ms: number) => timeout(ms === 10 * SECOND ? 100 : ms));
	t.after(() => limits.mock.restore());

	await look(0);

	assert.deepEqual(await states(), { "sandbox-0": "unreachable", "sandbox-1": "free" });
});

it("is still dirty after a restart", async () => {
	const on = await machine("sandbox-0.sandbox");
	const used = await session(on);
	await look(0);
	await archive(used);
	world = await world.restart();
	await look(LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
});

it("carries on after an error", async (t) => {
	const on = await machine("sandbox-0.sandbox");
	await look(0);
	assert.deepEqual(await states(), { "sandbox-0": "free" });
	const lines: string[] = [];
	const log = mock.method(console, "log", (line: string) => lines.push(line));
	t.after(() => log.mock.restore());
	const read = mock.method(AbortSignal, "timeout", () => {
		throw new RangeError("a secret");
	});

	await look(LOOK);
	read.mock.restore();

	// What it can't know is never free
	assert.deepEqual(await states(), { "sandbox-0": "unreachable" });
	assert.ok(
		lines.some((line) => line.includes("RangeError")),
		lines.join("\n"),
	);
	assert.ok(!lines.join("\n").includes("a secret"));
	await session(on);
	await look(2 * LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
});

it("writes keys and states for the deploy", async () => {
	const id = await machine("sandbox-0.sandbox");
	await look(0);
	const before = await stat(statusFile());
	assert.equal(
		await readFile(statusFile(), "utf8"),
		'{"sandboxes":[{"name":"sandbox-0","state":"free","publicKey":null}]}\n',
	);

	const publicKey = await useManagedKey(id);
	await look(LOOK);

	assert.deepEqual(await status(), [{ name: "sandbox-0", state: "free", publicKey }]);
	// Another file in its place, so nobody reads half of one
	assert.notEqual((await stat(statusFile())).ino, before.ino);
});

/** As if Pi Roam had made a key for this machine. Its own way needs a vault, which on a Mac is the real keychain. */
async function useManagedKey(machine: MachineId): Promise<string> {
	const { SshStore } = await import(
		new URL("../node_modules/@earendil-works/pi-roam/plugins/ssh/store.ts", import.meta.url).href
	);
	const publicKey = "ssh-ed25519 AAAAC3Nz pi-roam-ssh";
	await world.root(async (ctx) => {
		const store = (await ctx.get(SshStore, {} as never)) as unknown as HostStore;
		const stored = await store.hosts.get(machine, ctx);
		const signIn = { kind: "managed", token: "none", publicKey };
		await store.set({ thing: machine, host: { ...stored, signIn } }, ctx);
	});
	return publicKey;
}

type HostStore = {
	readonly hosts: { get(machine: string, context: Context): Promise<object> };
	set(args: { readonly thing: string; readonly host: object }, context: Context): Promise<null>;
};

const claim = (on: MachineId, by: WorkspaceId) =>
	world.root(async (ctx) => (await ctx.get(Sandboxes, {})).claim({ machine: on, session: by }, ctx));
const TAKEN = { granted: false, sandbox: "sandbox-0", reason: "in_use" } as const;

it("lets one session at a time use a sandbox, and tells the others which are free", async () => {
	const [on, other] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	const [first, second] = [await session(on, "First"), await session(on, "Second")];
	const same = await machine("sandbox-0.sandbox");
	await look(0);

	// Together, as two agents would
	const answers = await Promise.all([claim(on, first), claim(on, second)]);
	assert.equal(answers.filter(({ granted }) => granted).length, 1);
	const [holder, waiting] = answers[0]!.granted ? [first, second] : [second, first];

	assert.deepEqual(await claim(on, holder), { granted: true });
	const free = [{ name: "sandbox-1", machine: other }];
	assert.deepEqual(await claim(on, waiting), { ...TAKEN, free });
	// Also by its other name
	assert.deepEqual(await claim(same, waiting), { ...TAKEN, free });
	assert.deepEqual(await claim(other, waiting), { granted: true });
	const third = await session(on, "Third");
	assert.deepEqual(await claim(on, third), { ...TAKEN, free: [] });
	world = await world.restart();
	assert.deepEqual(await claim(on, holder), { granted: true });
	assert.equal((await claim(on, third)).granted, false);
});

it("leaves a sandbox to the session that was there first, even if it never asked", async () => {
	const on = await machine("sandbox-0.sandbox");
	const [there, newcomer] = [await session(on, "First"), await session(on, "Second")];
	assert.equal((await claim(on, newcomer)).granted, false);
	assert.deepEqual(await claim(on, there), { granted: true });
});

it("keeps a claim that is made during the first look at a sandbox", async () => {
	const on = await machine("sandbox-0.sandbox");
	let first: WorkspaceId | undefined;
	// The look asks whether it can be reached after it read the sessions
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = async (...asked) => {
		if (first === undefined) {
			first = await session(on);
			await claim(on, first);
		}
		return run(...asked);
	};
	await look(0);
	assert.equal((await claim(on, await session(on))).granted, false);
});

it("gives a sandbox to a waiting session only once it is cleaned", async () => {
	const on = await machine("sandbox-0.sandbox");
	const [holder, waiting] = [await session(on, "First"), await session(on, "Second")];
	await claim(on, holder);
	await look(0);
	await archive(holder);
	await look(LOOK);
	assert.deepEqual(await claim(on, waiting), { ...TAKEN, free: [] });

	// The waiting session doesn't keep it from being cleaned
	await look(DUE);
	assert.deepEqual(await claim(on, waiting), { ...TAKEN, reason: "cleaning", free: [] });
	assert.deepEqual(await claim(on, holder), { ...TAKEN, reason: "cleaning", free: [] });
	await eventually(async () => assert.deepEqual(cleans, [{ machine: on, name: "first" }]));
	let now = DUE;
	await eventually(async () => {
		now += LOOK;
		await look(now);
		assert.deepEqual(await claim(on, waiting), { granted: true });
	});
	await look(now + LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
	assert.equal(cleans.length, 1);
});

const takeBack = (name: string, session: WorkspaceId) =>
	world.root(async (ctx) => (await ctx.get(Sandboxes, {})).takeBack({ name, session }, ctx));

it("takes a sandbox from a session at once, and doesn't give it back by itself", async () => {
	const on = await machine("sandbox-0.sandbox");
	const [holder, other] = [await session(on, "First"), await session(undefined, "Second")];
	await claim(on, holder);
	await look(0);
	assert.equal(await takeBack("sandbox-0", other), "not_held");

	// Two quick presses
	const answers = await Promise.all([takeBack("sandbox-0", holder), takeBack("sandbox-0", holder)]);
	assert.deepEqual(answers.sort(), ["not_held", "released"]);

	// It hears of it once, then waits like any other
	assert.deepEqual(await claim(on, holder), { ...TAKEN, reason: "taken", free: [] });
	assert.deepEqual(await claim(on, holder), { ...TAKEN, reason: "cleaning", free: [] });
	// Without the ten minutes, and without another look being asked for
	await eventually(async () => assert.deepEqual(cleans, [{ machine: on, name: "first" }]));
	world = await world.restart();
	const now = await looksUntil(LOOK, { "sandbox-0": "free" });
	await look(now + LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "free" });

	// Its agent may still ask for it
	assert.deepEqual(await claim(on, holder), { granted: true });
	await look(now + 2 * LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });

	// One that asks only after the cleaning hears that its files moved, and that it may start again
	assert.equal(await takeBack("sandbox-0", holder), "released");
	await eventually(async () => assert.equal((await states())["sandbox-0"], "cleaning"));
	await looksUntil(now + 3 * LOOK, { "sandbox-0": "free" });
	const again = { ...TAKEN, reason: "taken", free: [{ name: "sandbox-0", machine: on }] };
	assert.deepEqual(await claim(on, holder), again);
	assert.deepEqual((await waitingFor(boss, top)).sessions, []);
	assert.deepEqual(await claim(on, holder), { granted: true });
});

it("still answers a page from before this version", async () => {
	const on = await machine("sandbox-0.sandbox");
	const id = await session(on, "First");
	await look(0);

	const sandboxes = await world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKindV2.contract, { workspace: top, thing: item as never });
			return until(withTicks(held, "read")!.sandboxes, () => true, ctx);
		},
		context,
		{ principal: boss },
	);

	assert.deepEqual(sandboxes[0]?.sessions, [{ id, name: "First" }]);

	const since = await world.server.host.root(
		async (ctx) => {
			const held = await ctx.get(SandboxesKindV3.contract, { workspace: top, thing: item as never });
			return (await until(withTicks(held, "read")!.sandboxes, () => true, ctx))[0]?.sessions[0]?.since;
		},
		context,
		{ principal: boss },
	);
	assert.ok(since);
});

it("lets only the owner free a sandbox", async () => {
	const friend = await person(world.server, { name: "Sam", in: [shared], role: admin }, context);
	const on = await machine("sandbox-0.sandbox");
	const [holder, other] = [await session(on), await session(on)];
	await claim(on, holder);
	await look(0);

	// In a project of theirs, a friend isn't even offered it
	assert.equal(await free(friend, "sandbox-0", holder, shared), undefined);
	// One that became an administrator here is, but may not
	const things = await thingsStore(world.server.host, context);
	const party = { kind: "person", person: friend.person } as const;
	await things.setRole({ workspace: top, party, role: admin, source: BY, by: BY } as never, context);
	assert.deepEqual(await free(friend, "sandbox-0", holder), { error: "not_allowed" });
	assert.deepEqual(await restart("sandbox-0", friend), { error: "not_allowed" });
	assert.deepEqual(await configure({ number: 1 }, friend), { error: "not_allowed" });
	assert.deepEqual(manager.changes, []);

	// Or nothing would be looked at: see "a friend can add machines"
	await things.unsetRole({ workspace: top, party }, context);

	assert.deepEqual(await free(boss, "sandbox-0", other), { error: "not_held" });
	// Nobody ever wrote in this session, so no agent of it ever ran
	assert.deepEqual(await free(boss, "sandbox-0", holder), { ok: true });
	assert.deepEqual(await free(boss, "sandbox-0", holder), { error: "not_held" });
	await eventually(async () => assert.equal(cleans.length, 1));
});

it("stops the agent before it frees its sandbox", async () => {
	const on = await machine("sandbox-0.sandbox");
	await look(0);
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = async (machine, command, signal) => {
		if (command[0] === "/bin/mkdir") await mkdir(command.at(-1)!, { recursive: true });
		return run(machine, command, signal);
	};
	await chooseModel(world, [callAnswer("bash", { command: "sleep 30" }), "Done."]);
	assert.deepEqual(await world.ask(start("c1")), { ok: null });
	const id = await sessionOfTask("c1");
	assert.deepEqual(await world.ask({ ask: "status", conversation: "c1" }), { ok: "running" });
	const before: unknown[] = [];
	clean = async () => {
		before.push(await world.ask({ ask: "status", conversation: "c1" }));
		return 0;
	};

	assert.deepEqual(await free(boss, "sandbox-0", id), { ok: true });

	await eventually(async () => assert.deepEqual(before, [{ ok: "paused" }]));
	assert.equal((await claim(on, id)).granted, false);
});

it("says who uses a sandbox, since when, and for what", async () => {
	const friend = await person(world.server, { name: "Sam", in: [shared], role: editor }, context);
	const [one, two] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	const start = (who: typeof friend, on: MachineId, name: string) =>
		world.root(async (ctx) => {
			const location = { kind: "folder" as const, location: { machine: on, folder: world.folder } };
			const by = { kind: "person", person: who.person } as const;
			const made = { workspace: shared, name, by, input: { location, model: null } };
			return (await makeWorkspace(await ctx.get(Things, {}), SessionWorkspace, made, ctx)).workspace;
		});
	const theirs = await start(friend, one, "Sam's");
	const mine = await start(boss, await machine("sandbox-2.sandbox"), "Mine");
	const task = await session(two, "HEX-1");
	const row = { conversation: "c1", session: sessionOf(task), request: "", digest: "", sentAt: 0, delivered: true };
	await world.root(async (ctx) =>
		(await ctx.get(ConversationStore, {})).save({ ...row, started: true } as never, ctx),
	);
	const before = Date.now();
	await look(0);

	const sessions = (await read(friend, shared)).flatMap((sandbox) => sandbox.sessions);

	const hidden = sessions.map(({ since, ...shown }) => ({ ...shown, isKnown: since >= before }));
	assert.deepEqual(hidden, [
		{ id: theirs, name: "Sam's", project: "aipet", by: "Sam", isTask: false, isKnown: true },
		{ id: task, name: "HEX-1", project: "aipet", by: "", isTask: true, isKnown: true },
		{ id: mine, name: "Mine", project: "aipet", by: boss.name, isTask: false, isKnown: true },
	]);
});

it("shows who waits until they get a sandbox", async () => {
	const friend = await person(world.server, { name: "Sam", in: [shared], role: editor }, context);
	const on = await machine("sandbox-0.sandbox");
	const [holder, seen, secret] = [await session(on, "First"), await session(on, "Seen"), await session(on, "Secret")];
	await (await thingsStore(world.server.host, context)).setPrivate({ workspace: secret, private: true }, context);
	await claim(on, holder);
	await look(0);
	const waiting = { ask: "waiting", conversation: "" };
	const task = { id: "p1", name: "HEX-2", since: 5 };
	assert.deepEqual(await world.ask({ ...waiting, tasks: JSON.stringify([task]) }), { ok: null });
	assert.deepEqual(await world.ask({ ...waiting, tasks: '[{"id":1}]' }), { error: "failed" });
	for (const one of [seen, seen, secret]) assert.equal((await claim(on, one)).granted, false);
	await look(LOOK);
	const shownTo = async (who: PiRoamPrincipal, where: WorkspaceId) => {
		const { tasks, sessions, others } = await waitingFor(who, where);
		return { tasks, sessions: sessions.map(({ name }) => name), others };
	};

	assert.deepEqual(await shownTo(boss, top), { tasks: [task], sessions: ["Seen", "Secret"], others: 0 });
	assert.deepEqual(await shownTo(friend, shared), { tasks: [], sessions: ["Seen"], others: 2 });

	await archive(secret);
	await machine("sandbox-1.sandbox").then((other) => claim(other, seen));
	await world.ask({ ...waiting, tasks: "[]" });
	await look(2 * LOOK);
	assert.deepEqual(await shownTo(boss, top), { tasks: [], sessions: [], others: 0 });

	// Nobody writes in it any more
	const gaveUp = await session(on, "Gave up");
	await look(3 * LOOK);
	await claim(on, gaveUp);
	await look(4 * LOOK);
	assert.deepEqual((await shownTo(boss, top)).sessions, ["Gave up"]);
	await look(25 * 60 * 60 * SECOND);
	assert.deepEqual((await shownTo(boss, top)).sessions, []);
});

it("finishes a cleaning that the version before claims began", async () => {
	const on = await machine("sandbox-0.sandbox");
	const row = { name: "sandbox-0", isDirty: true, quietSince: 0, isCleaning: true, job: "old" };
	await world.root(async (ctx) => (await ctx.get(SandboxStore, {})).save(row, ctx));
	const waiting = await session(on);
	await look(0);
	assert.deepEqual(await claim(on, waiting), { ...TAKEN, reason: "cleaning", free: [] });
	await eventually(async () => assert.equal(cleans.length, 1));
});

it("gives a sandbox back to a session that is restored in time", async () => {
	const on = await machine("sandbox-0.sandbox");
	const [holder, waiting] = [await session(on), await session(on)];
	await claim(on, holder);
	await archive(holder);
	await look(0);
	await archive(holder, false);
	assert.deepEqual(await claim(on, holder), { granted: true });
	await look(QUIET_MS);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
	assert.equal((await claim(on, waiting)).granted, false);
});

it("cleans a sandbox whose session came and went between two looks", async () => {
	const on = await machine("sandbox-0.sandbox");
	await look(0);
	const quick = await session(on);
	await claim(on, quick);
	await archive(quick);
	await look(LOOK);
	assert.deepEqual(await states(), { "sandbox-0": "in_use" });
	await look(DUE);
	await eventually(async () => assert.equal(cleans.length, 1));
});

it("leaves other machines alone", async () => {
	const on = await machine("build.example.com");
	const [first, second] = [await session(on), await session(on)];
	assert.deepEqual([await claim(on, first), await claim(on, second)], [{ granted: true }, { granted: true }]);
});

it("stops an agent in a sandbox that another session uses, until it moves to a free one", async () => {
	const [on, other] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	const configure = "pi__sessions__session__configure";
	const move = { location: { machine: other, folder: world.folder } };
	const script = [
		callAnswer("bash", { command: "true" }),
		callAnswer("codemode", { code: `return await tools.${configure}(${JSON.stringify(move)})` }),
		callAnswer("bash", { command: "echo ran-$((40 + 2))" }),
		"Done.",
	];
	const provider = await chooseModel(world, script);
	await claim(on, await session(on, "First"));
	const model = { provider, model: ids.model("faux-1"), thinking: "off" } as const;
	const second = await session(on, "Second", shared, model);
	await look(0);

	const results = await toolResults(second);

	assert.match(results[0]!, /Another session is using sandbox-0.*sandbox-1 is free/);
	// Worked out by the shell, so only a command that ran says it
	assert.match(results[2]!, /ran-42/);
	assert.deepEqual(await claim(other, await session(other, "Third")), { ...TAKEN, sandbox: "sandbox-1", free: [] });
});

const start = (conversation: string) => {
	const folder = join(world.folder, conversation);
	return { ask: "start", conversation, folder, text: "Go", title: conversation, project: "aipet", sandbox: "yes" };
};
const hasFree = () => world.ask({ ask: "free_sandbox", conversation: "" });
const sessionOfTask = (conversation: string) =>
	world.root(async (ctx) => (await sessionFor(conversation, ctx)) as string as WorkspaceId);

const parentOf = (workspace: WorkspaceId) =>
	world.root(async (ctx) => {
		const { info } = await ctx.get(Workspace, { workspace });
		return (await until(info, () => true, ctx)).parent;
	});

it("runs a task in a free sandbox of its own, and gives it back", async () => {
	const [used, on] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	assert.deepEqual(await hasFree(), { ok: false });
	await look(0);
	// Came since the look, and never asked
	await session(used, "A friend's");
	const made: string[] = [];
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = async (machine, command, signal) => {
		if (command[0] === "/bin/mkdir") {
			made.push(`${machine} ${command.at(-1)}`);
			await mkdir(command.at(-1)!, { recursive: true });
		}
		return run(machine, command, signal);
	};
	await chooseModel(world, [callAnswer("bash", { command: "echo ran-$((40 + 2))" }), "Done."]);
	assert.deepEqual(await hasFree(), { ok: true });

	assert.deepEqual(await world.ask(start("c1")), { ok: null });

	assert.deepEqual(made, [`${on} ${join(world.folder, "c1")}`]);
	assert.deepEqual(await world.ended("c1"), { ok: "finished" });
	assert.deepEqual(await world.ask({ ask: "last_message", conversation: "c1" }), { ok: "Done." });
	const id = await sessionOfTask("c1");
	assert.deepEqual(await claim(on, id), { granted: true });
	// The project that the task names, so that the friends in it see it
	assert.equal(await parentOf(id), shared);
	assert.deepEqual(await hasFree(), { ok: false });
	assert.deepEqual(await world.ask(start("c2")), { error: "no_sandbox" });

	await look(SECOND);
	assert.deepEqual(await world.ask({ ask: "release", conversation: "c1" }), { ok: null });
	assert.deepEqual(await world.ask({ ask: "release", conversation: "c1" }), { error: "not_found" });
	await look(LOOK);
	await look(DUE);
	await eventually(async () => assert.deepEqual(cleans, [{ machine: on, name: "c1" }]));
});

/** Disables or enables This device in the project, as this person. */
const setDevice = (principal: PagePerson, shown: boolean) =>
	world.server.host.root(
		async (ctx) => {
			const device = await until((await ctx.get(OneThing, { kind: ThisDevice.name })).thing, (id) => id !== "", ctx);
			const place = withTicks(await ctx.get(Workspace, { workspace: shared }), "hide");
			if (place === undefined) return false;
			await place.hideThing({ thing: device as ThingId, shown }, ctx);
			return true;
		},
		context,
		{ principal },
	);

it("keeps the friends in a project, and its tasks, off the server", async () => {
	const friend = await person(world.server, { name: "Sam", in: [shared], role: participant }, context);
	const onlySandboxes = (project: string) => world.ask({ ask: "sandbox_only", conversation: "", project });
	assert.deepEqual(await onlySandboxes("aipet"), { ok: false });
	assert.deepEqual(await onlySandboxes("New"), { ok: false });

	assert.equal(await setDevice(boss, false), true);

	assert.deepEqual(await onlySandboxes("AIPET"), { ok: true });
	assert.equal(await setDevice(friend, true), false);
	await mkdir(start("c1").folder);
	assert.deepEqual(await world.ask({ ...start("c1"), sandbox: "" }), { error: "failed" });
	assert.equal(await sessionOfTask("c1"), undefined);
});

it("tells an agent without a machine which sandbox is free", async () => {
	const on = await machine("sandbox-0.sandbox");
	const provider = await chooseModel(world, [callAnswer("bash", { command: "true" }), "Done."]);
	// Its default folder is on This device, as in every project before it is shared
	await setDevice(boss, false);
	const model = { provider, model: ids.model("faux-1"), thinking: "off" } as const;
	const lost = await session(undefined, "Lost", shared, model);
	await look(0);

	const [answer] = await toolResults(lost);

	assert.match(answer!, new RegExp(`no machine.*sandbox-0 is free.*"machine":"${on}"`));
});

it("sends no agent without a machine to a sandbox that a session just entered", async () => {
	const on = await machine("sandbox-0.sandbox");
	const provider = await chooseModel(world, [callAnswer("bash", { command: "true" }), "Done."]);
	await setDevice(boss, false);
	const model = { provider, model: ids.model("faux-1"), thinking: "off" } as const;
	const lost = await session(undefined, "Lost", shared, model);
	await look(0);
	await session(on, "Came since");

	const [answer] = await toolResults(lost);

	assert.match(answer!, /no machine.*No sandbox is free/);
});

it("keeps no sandbox for a task that couldn't start", async () => {
	const on = await machine("sandbox-0.sandbox");
	await look(0);
	let friend: WorkspaceId | undefined;
	// A friend's agent asks for it while the task starts
	(globalThis as unknown as Record<symbol, RunCommand>)[RUN] = async (machine, command, signal) => {
		if (command[0] !== "/bin/mkdir") return run(machine, command, signal);
		await mkdir(command.at(-1)!, { recursive: true });
		friend = await session(on);
		await claim(on, friend);
		return 0;
	};

	assert.deepEqual(await world.ask(start("c1")), { error: "no_sandbox" });

	assert.equal(await sessionOfTask("c1"), undefined);
	await archive(friend!);
	await look(LOOK);
	// The task's own session is gone too, or this would be in use
	await looksUntil(DUE, { "sandbox-0": "free" });
});

/** What its tools answered, once the model in `session` was sent a message and said "Done.". */
async function toolResults(workspace: WorkspaceId): Promise<readonly string[]> {
	const textOf = (content: unknown) => (content as { text?: string }[]).map(({ text = "" }) => text).join("");
	return world.server.host.root(
		async (ctx) => {
			const agent = await agentOf(workspace, ctx);
			const main = await until(agent.main, (key) => key !== null, ctx);
			const feed = await ctx.get(AgentConversation, { session: sessionOf(workspace), conversation: main! });
			await withTicks(feed, "send")!.submit({ parts: ["Go."], whenBusy: "steer", requestId: uuidv7() }, ctx);
			const messages = (view: unknown) =>
				(view as ConversationView | null)?.entries.flatMap(({ model }) => model?.[0] ?? []) ?? [];
			const isDone = (view: unknown) =>
				messages(view).some(({ role, content }) => role === "assistant" && textOf(content) === "Done.");
			const view = await until(withTicks(feed, "read")!.view, isDone, within("the answer", ctx));
			return messages(view).flatMap(({ role, content }) => (role === "toolResult" ? [textOf(content)] : []));
		},
		context,
		{ principal: boss },
	);
}

it("restarts a free sandbox for a new size at once, and one in use when it is free", async () => {
	const [used] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	const holder = await session(used);
	await look(0);

	assert.deepEqual(await configure({ memoryGb: 6 }), { ok: true });
	const change = `PUT /settings ${JSON.stringify({ ...SETTINGS, memoryGb: 6 })}`;
	await eventually(async () => assert.deepEqual(manager.changes, [change, "POST /sandboxes/sandbox-1/restart"]));
	// Nobody gets it until it has restarted
	await eventually(async () => assert.deepEqual(await states(), { "sandbox-0": "in_use", "sandbox-1": "cleaning" }));
	const now = await looksUntil(LOOK, { "sandbox-0": "in_use", "sandbox-1": "free" });
	assert.deepEqual(
		(await poolFor(boss))?.sandboxes.map(({ memoryGb }) => memoryGb),
		[4, 6],
	);

	await archive(holder);
	await looksUntil(now + QUIET_MS, { "sandbox-0": "free", "sandbox-1": "free" });
	await eventually(async () => assert.equal(manager.changes.at(-1), "POST /sandboxes/sandbox-0/restart"));
	assert.equal(manager.changes.length, 3);
});

it("keeps a session's sandbox for it while the owner restarts that", async () => {
	const on = await machine("sandbox-0.sandbox");
	const [holder, other] = [await session(on), await session(on)];
	await claim(on, holder);

	assert.deepEqual(await restart("sandbox-0"), { ok: true });

	assert.deepEqual(manager.changes, ["POST /sandboxes/sandbox-0/restart"]);
	assert.deepEqual(await claim(on, holder), { granted: true });
	assert.equal((await claim(on, other)).granted, false);
	assert.deepEqual(cleans, []);
});

it("tells a restart from a clean-up", async () => {
	const first = await machine("sandbox-0.sandbox");
	await machine("sandbox-1.sandbox");
	const holder = await session(first);
	await claim(first, holder);
	await look(0);
	assert.deepEqual(await restarting(), []);

	// A free one, which is kept from everybody until it is back
	assert.deepEqual(await restart("sandbox-1"), { ok: true });
	await look(1);
	assert.deepEqual([(await states())["sandbox-1"], await restarting()], ["cleaning", ["sandbox-1"]]);

	// One that is down, though nobody restarted it
	manager.starting = ["sandbox-0"];
	await look(2);
	assert.deepEqual(await restarting(), ["sandbox-1"]);

	// One in use, which only the manager knows of
	assert.deepEqual(await restart("sandbox-0"), { ok: true });
	await look(3);
	assert.deepEqual((await restarting()).toSorted(), ["sandbox-0", "sandbox-1"]);

	// Free as soon as it answers, even if the manager is slower
	manager.starting = ["sandbox-0", "sandbox-1"];
	await looksUntil(3 * LOOK, { "sandbox-0": "in_use", "sandbox-1": "free" });
	assert.deepEqual(await restarting(), ["sandbox-0"]);
	// It never came back
	await look(20 * LOOK);
	assert.deepEqual(await restarting(), []);

	// It came back, and then broke
	assert.deepEqual(await restart("sandbox-0"), { ok: true });
	await look(4);
	manager.starting = [];
	await look(5);
	manager.starting = ["sandbox-0"];
	await look(6);
	assert.deepEqual(await restarting(), []);
});

it("never switches off a sandbox that is in use", async () => {
	const [first, second] = [await machine("sandbox-0.sandbox"), await machine("sandbox-1.sandbox")];
	// It never asked, and came after the last look
	const holder = await session(second);

	assert.deepEqual(await configure({ number: 1 }), { error: "in_use" });
	assert.deepEqual(manager.changes, []);
	assert.deepEqual(await claim(second, holder), { granted: true });
	assert.deepEqual(await claim(first, await session(first)), { granted: true });
});

it("gives nobody a sandbox that is switched off, until it is back", async () => {
	const on = await machine("sandbox-1.sandbox");
	await look(0);

	assert.deepEqual(await configure({ number: 1 }), { ok: true });

	const asking = await session(on);
	assert.equal((await claim(on, asking)).granted, false);
	// It still answers for a moment, and that doesn't count
	await look(LOOK);
	await look(2 * LOOK);
	assert.equal((await claim(on, asking)).granted, false);

	assert.deepEqual(await configure({ number: 2 }), { ok: true });
	await eventually(async () => {
		await look(3 * LOOK);
		assert.deepEqual(await claim(on, asking), { granted: true });
	});
});

it("says so when the sandbox manager doesn't answer, and still shows the sandboxes", async () => {
	const on = await machine("sandbox-0.sandbox");
	manager.isDown = true;
	await look(0);

	assert.equal(await poolFor(boss), null);
	assert.deepEqual(await states(), { "sandbox-0": "free" });
	assert.deepEqual(await restart("sandbox-0"), { error: "unavailable" });
	assert.deepEqual(await configure({ memoryGb: 6 }), { error: "unavailable" });
	// It was only kept for the restart
	await looksUntil(LOOK, { "sandbox-0": "free" });
	assert.deepEqual(await claim(on, await session(on)), { granted: true });
});

it("switches off a sandbox that never came back from a restart", async () => {
	await machine("sandbox-0.sandbox");
	// The third has no machine, so no look ever reaches it
	assert.deepEqual(await configure({ number: 3 }), { ok: true });
	assert.deepEqual(await restart("sandbox-2"), { ok: true });

	assert.deepEqual(await configure({ number: 2 }), { ok: true });
	assert.deepEqual(await configure({ number: 3 }), { ok: true });
	assert.deepEqual(await configure({ number: 2 }), { ok: true });

	assert.equal(manager.settings.number, 2);
});

it("gives nobody a sandbox that is about to be switched off, though the manager stopped answering", async () => {
	const on = await machine("sandbox-1.sandbox");
	await look(0);
	manager.isHalfDone = true;

	assert.deepEqual(await configure({ number: 1 }), { error: "unavailable" });
	await look(LOOK);
	await look(2 * LOOK);

	assert.deepEqual(await states(), { "sandbox-1": "cleaning" });
	assert.equal((await claim(on, await session(on))).granted, false);
});
