// Shows people which sandboxes there are and which sessions use them, and starts the looks. The looks themselves are in
// `sandbox-keeper.ts`.
import { join } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import {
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
	type Self,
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
import { Claimed, type Sandbox, SandboxesKind } from "./contract.ts";
import { tasksPlugin } from "./plugin.ts";
import { NOTHING, SandboxKeeper, type Shown } from "./sandbox-keeper.ts";
import { Items, Sessions } from "./sandbox-sight.ts";
import type { ServerHost } from "./sessions.ts";
import { SandboxStore } from "./store.ts";

const STATUS_FILE = ".local/state/sandboxes/status.json";
const NAMES_LIMIT_MS = 20_000;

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
		/** A sandbox that nobody uses, and the project with its machine. For a task, which then claims it. */
		free: method(obj({}), union([obj({ place: WorkspaceId, machine: MachineId }), nul()])),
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
			free: async (_none, ctx) => (await keeper.free(ctx)) ?? null,
			makeFolder: ({ machine, folder }, ctx) => keeper.makeFolder(machine, folder, ctx),
		};
	});
	thingServer(host, SandboxesKind, {
		implement: ({ thing, caller, self }) => ({
			sandboxes: () => sandboxesFor(thing, caller, self),
			claim: async ({ machine }, ctx) => {
				// Never happens: only agents get it
				if (caller.kind !== "agent") throw new Error("Only an agent may claim a sandbox");
				const session = caller.session as string as WorkspaceId;
				return (await ctx.get(Sandboxes, {})).claim({ machine, session }, ctx);
			},
		}),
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

/** What this person may read: any session's use, but only the names that Pi Roam shows them itself. */
function sandboxesFor(thing: ThingId, caller: Caller, self: Self<PiRoamPrincipal>): Watchable<Sandbox[]> {
	if (caller.kind !== "person") return constant([]);
	const runtime = self.registry(ServerRuntime);
	const principal: PiRoamPrincipal = { kind: "person", person: caller.person, name: "" };
	return self.follow(self.registry(LastLook), async ({ item, sandboxes }, _observer, context) => {
		if (item !== thing) return { value: [], detach: () => {} };
		const ids = sandboxes.flatMap(({ sessions }) => sessions.map(({ id }) => id));
		const names = await namesFor(ids, principal, runtime.value.host, context);
		const value = sandboxes.map((sandbox) => ({
			...sandbox,
			sessions: sandbox.sessions.flatMap(({ id }) => (names.has(id) ? [{ id, name: names.get(id)! }] : [])),
		}));
		return { value, detach: () => {} };
	});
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
