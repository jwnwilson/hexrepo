// Shows people which sandboxes there are and which sessions use them, and starts the looks. The looks themselves are in
// `sandbox-keeper.ts`.
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import {
	awaitWithContext,
	BACKGROUND_CONTEXT,
	type Caller,
	type Context,
	constant,
	type FacetHost,
	int,
	method,
	nul,
	obj,
	type PiRoamPrincipal,
	type Reference,
	reportError,
	type Self,
	type SessionId,
	str,
	TARGET_NAMES_CHUNK,
	TargetNames,
	type ThingId,
	union,
	until,
	type Watchable,
	WorkspaceId,
	withAbortSignal,
} from "@earendil-works/pi-roam/v1";
import { MachineId } from "@earendil-works/pi-roam/v1/environments";
import { ServerRuntime, serveSelections, thingServer } from "@earendil-works/pi-roam/v1/server";
import { MachineConnections } from "@earendil-works/pi-roam/v1/server/environments";
import {
	Claimed,
	type Freed,
	FreeSandboxes,
	Managed,
	type Pool,
	PoolSettings,
	type Sandbox,
	SandboxesKind,
	type SandboxSession,
	type Waiting,
	WaitingTasks,
} from "./contract.ts";
import { sandboxManager } from "./manager.ts";
import { tasksPlugin } from "./plugin.ts";
import { NOTHING, SandboxKeeper, type Shown, type ShownSession } from "./sandbox-keeper.ts";
import { Items, isOwner, Sessions } from "./sandbox-sight.ts";
import { stopSession } from "./session-runs.ts";
import type { ServerHost } from "./sessions.ts";
import { Released, SandboxStore } from "./store.ts";

const STATUS_FILE = ".local/state/sandboxes/status.json";
const NAMES_LIMIT_MS = 20_000;
const STOP_LIMIT_MS = 60_000;
const NOBODY: Waiting = { tasks: [], sessions: [], others: 0 };

/** With every session's name: `SandboxesKind` takes out what its reader may not see. */
const LastLook = tasksPlugin.registry<Shown, Shown>("sandboxes-last-look", { version: 1 });

export const Sandboxes = tasksPlugin.local("sandboxes-keeper", {
	version: 1,
	params: {},
	members: {
		/** Looks once, and starts what is due. It never waits for a `clean`. */
		look: method(obj({ now: int() })),
		/** Asked before an agent of this session uses a machine. It gives a free sandbox to the first that asks. */
		claim: method(obj({ machine: MachineId, session: WorkspaceId }), Claimed),
		/** Shows these tasks as waiting for a sandbox, until the next time. */
		showTasks: method(obj({ tasks: WaitingTasks })),
		/** Takes a sandbox from this session and starts to clean it, if the session has it. */
		takeBack: method(obj({ name: str(), session: WorkspaceId }), Released),
		restart: method(obj({ name: str() }), Managed),
		configure: method(PoolSettings, Managed),
		/** A sandbox that nobody uses, and the project with its machine. For a task, which then claims it. */
		free: method(obj({}), union([obj({ place: WorkspaceId, machine: MachineId }), nul()])),
		/** Those that nobody uses, for an agent without a machine. */
		listFree: method(obj({}), FreeSandboxes),
		/** Answers with the sandbox's home folder. */
		makeFolder: method(obj({ machine: MachineId, folder: str() }), str()),
	},
});

export function serveSandboxes(host: FacetHost<PiRoamPrincipal>, log: (line: string) => void): void {
	serveSelections(host, [Items, Sessions]);
	host.serve(LastLook, { compose: ([look]) => look?.value ?? NOTHING });
	host.serve(Sandboxes, (_params, self) => {
		const runtime = self.registry(ServerRuntime);
		const machines = self.registry(MachineConnections);
		const shown = self.writable(NOTHING);
		self.contribute(LastLook, shown);
		const ended = new AbortController();
		self.open(
			async () => ended,
			() => ended.abort(),
		);
		const keeper = new SandboxKeeper({
			host: () => runtime.value.host,
			machines: () => machines.value,
			manager: sandboxManager(),
			statusFile: () => join(runtime.value.home, STATUS_FILE),
			show: (value) => shown.set(value),
			log,
			signal: ended.signal,
		});
		return {
			look: async ({ now }) => {
				await keeper.look(now);
				return null;
			},
			claim: ({ machine, session }, ctx) => keeper.claim(machine, session, ctx),
			showTasks: async ({ tasks }) => {
				keeper.showTasks(tasks);
				return null;
			},
			takeBack: ({ name, session }, ctx) => keeper.takeBack(name, session, ctx),
			restart: ({ name }, ctx) => keeper.restart(name, ctx),
			configure: (settings, ctx) => keeper.configure(settings, ctx),
			free: async (_none, ctx) => (await keeper.free(ctx)) ?? null,
			listFree: (_none, ctx) => keeper.listFree(ctx),
			makeFolder: ({ machine, folder }, ctx) => keeper.makeFolder(machine, folder, ctx),
		};
	});
	thingServer(host, SandboxesKind, {
		implement: ({ thing, caller, self }) => {
			const runtime = self.registry(ServerRuntime);
			/** An administrator here isn't always the owner. */
			const isAllowed = async (ctx: Context) =>
				caller.kind === "person" &&
				(await runtime.value.host.root((server) => isOwner(caller.person, server), ctx));
			return {
				sandboxes: () => readLook<Sandbox[]>([], sandboxesFor, { thing, caller, self }),
				waiting: () => readLook(NOBODY, waitingFor, { thing, caller, self }),
				pool: () => readLook<Pool | null>(null, ({ pool }) => pool, { thing, caller, self }),
				restarting: () => readLook<string[]>([], ({ restarting }) => restarting, { thing, caller, self }),
				free: async ({ name, session }, ctx) => {
					if (!(await isAllowed(ctx))) return { error: "not_allowed" };
					// Goes on if the page is closed, so that a stopped session doesn't keep the sandbox
					return awaitWithContext(freeSandbox(name, session, runtime.value.host), ctx);
				},
				restart: async ({ name }, ctx) => {
					if (!(await isAllowed(ctx))) return { error: "not_allowed" };
					return (await ctx.get(Sandboxes, {})).restart({ name }, ctx);
				},
				configure: async (settings, ctx) => {
					if (!(await isAllowed(ctx))) return { error: "not_allowed" };
					return (await ctx.get(Sandboxes, {})).configure(settings, ctx);
				},
				listFree: async (_none, ctx) => (await ctx.get(Sandboxes, {})).listFree({}, ctx),
				claim: async ({ machine }, ctx) => {
					// Never happens: only agents get it
					if (caller.kind !== "agent") throw new Error("Only an agent may claim a sandbox");
					const session = caller.session as string as WorkspaceId;
					return (await ctx.get(Sandboxes, {})).claim({ machine, session }, ctx);
				},
			};
		},
		accepts: {
			5: {},
			4: {},
			3: {},
			2: {
				state: {
					sandboxes: (sandboxes) =>
						sandboxes.map(({ sessions, ...sandbox }) => ({
							...sandbox,
							sessions: sessions.map(({ id, name }) => ({ id, name })),
						})),
				},
				methods: {
					claim: {
						args: (args) => args,
						result: (claimed) => {
							if (claimed.granted) return claimed;
							const { reason } = claimed;
							return { ...claimed, reason: reason === "taken" ? "in_use" : reason };
						},
					},
				},
			},
		},
		made: async ({ thing, by }, ctx) => {
			if (by.kind === "person") await (await ctx.get(SandboxStore, {})).madeBy({ thing, person: by.person }, ctx);
		},
		deleted: async (thing, ctx) => {
			await (await ctx.get(SandboxStore, {})).forget({ thing }, ctx);
		},
	});
}

/** Looks until `signal` ends. */
export async function keepLooking(
	sandboxes: Reference<typeof Sandboxes>,
	pauseMs: number,
	context: Context,
	signal: AbortSignal,
): Promise<void> {
	while (!signal.aborted) {
		await sandboxes.look({ now: Date.now() }, context);
		await pause(pauseMs, undefined, { signal }).catch(() => {});
	}
}

type Reader = { readonly names: ReadonlyMap<string, string>; readonly isOwner: boolean };

/** What this caller may read of the last look, and `nothing` for an agent or another item. */
function readLook<T extends Sandbox[] | Waiting | Pool | string[] | null>(
	nothing: T,
	read: (shown: Shown, reader: Reader) => T,
	{ thing, caller, self }: { thing: ThingId; caller: Caller; self: Self<PiRoamPrincipal> },
): Watchable<T> {
	if (caller.kind !== "person") return constant(nothing);
	const runtime = self.registry(ServerRuntime);
	const { person } = caller;
	return self.follow(self.registry(LastLook), async (shown, _observer, context) => {
		if (shown.item !== thing) return { value: nothing, detach: () => {} };
		const sessions = [...shown.sandboxes.flatMap(({ sessions }) => sessions), ...shown.waiting];
		const ids = sessions.flatMap(({ id, parent }) => [id, parent]);
		const { host } = runtime.value;
		const [names, owns] = await Promise.all([
			namesFor(ids, { kind: "person", person, name: "" }, host, context),
			host.root((ctx) => isOwner(person, ctx), withAbortSignal(AbortSignal.timeout(NAMES_LIMIT_MS), context)),
		]);
		return { value: read(shown, { names, isOwner: owns }), detach: () => {} };
	});
}

/** Any session's use, but only the names that Pi Roam shows this person itself. */
function sandboxesFor({ sandboxes }: Shown, reader: Reader): Sandbox[] {
	return sandboxes.map((sandbox) => ({ ...sandbox, sessions: visible(sandbox.sessions, reader) }));
}

/** The same for those that wait. Tasks are only for the owner, as on the board. */
function waitingFor({ waiting, tasks }: Shown, reader: Reader): Waiting {
	const sessions = visible(waiting, reader);
	const shownTasks = reader.isOwner ? tasks : [];
	const others = waiting.length - sessions.length + tasks.length - shownTasks.length;
	return { tasks: shownTasks, sessions, others };
}

function visible(sessions: readonly ShownSession[], { names }: Reader): SandboxSession[] {
	return sessions.flatMap(({ id, parent, by, isTask, since }) => {
		const name = names.get(id);
		return name === undefined ? [] : [{ id, name, project: names.get(parent) ?? "", by, isTask, since }];
	});
}

/** Stops a session's agents, then takes its sandbox. In this order, so that nothing of theirs runs while it is cleaned. */
async function freeSandbox(name: string, session: WorkspaceId, host: ServerHost): Promise<Freed> {
	const within = (ms: number) => withAbortSignal(AbortSignal.timeout(ms), BACKGROUND_CONTEXT);
	const claim = await host.root(async (ctx) => {
		const store = await ctx.get(SandboxStore, {});
		return (await store.claims.one.page({ name }, 1, ctx)).items[0];
	}, within(NAMES_LIMIT_MS));
	// First, so that an old page never stops a session that has no sandbox
	if (claim?.session !== session) return { error: "not_held" };
	try {
		await host.root((ctx) => stopSession(session as string as SessionId, ctx), within(STOP_LIMIT_MS));
	} catch (error) {
		reportError("Sandboxes: could not stop a session", error, BACKGROUND_CONTEXT);
		return { error: "not_stopped" };
	}
	const answer = await host.root(
		async (ctx) => (await ctx.get(Sandboxes, {})).takeBack({ name, session }, ctx),
		within(NAMES_LIMIT_MS),
	);
	return answer === "released" ? { ok: true } : { error: "not_held" };
}

/** The names of those sessions that this person can see, asked as that person. */
async function namesFor(
	ids: readonly WorkspaceId[],
	principal: PiRoamPrincipal,
	host: ServerHost,
	context: Context,
): Promise<ReadonlyMap<string, string>> {
	const sorted = [...new Set(ids)].sort();
	const starts = sorted.flatMap((_id, index) => (index % TARGET_NAMES_CHUNK === 0 ? [index] : []));
	const read = (start: number) =>
		host.root(
			async (ctx) => {
				const workspaces = sorted.slice(start, start + TARGET_NAMES_CHUNK).join(",");
				const held = await ctx.get(TargetNames, { workspaces, things: "", at: "" as WorkspaceId });
				return (await until(held.workspaces, () => true, ctx)).rows;
			},
			withAbortSignal(AbortSignal.timeout(NAMES_LIMIT_MS), context),
			{ principal },
		);
	const rows = (await Promise.all(starts.map(read))).flat();
	return new Map(rows.map(({ workspace, name }) => [workspace, name]));
}
