// Looks at the sandboxes, cleans the ones that are due, and tells what it found. The rules are in `occupancy.ts`.
import { randomUUID } from "node:crypto";
import { mkdir, rename, rm, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { isDeepStrictEqual } from "node:util";
import {
	arr,
	awaitWithContext,
	BACKGROUND_CONTEXT,
	bool,
	type Context,
	int,
	obj,
	type Static,
	str,
	WorkspaceId,
	withAbortSignal,
} from "@earendil-works/pi-roam/v1";
import type { MachineId } from "@earendil-works/pi-roam/v1/environments";
import { Things } from "@earendil-works/pi-roam/v1/server";
import { type MachineHost, type MachineKeep, reachMachine } from "@earendil-works/pi-roam/v1/server/environments";
import { type Claimed, SandboxState, type WaitingTask, WaitingTasks } from "./contract.ts";
import { claimed, cleaned, NEW, type Next, needsCheck, next, type Remembered, type Seen } from "./occupancy.ts";
import { readSight, type SeenSandbox, type Sight, starterOf, type UsedBy } from "./sandbox-sight.ts";
import type { ServerCtx, ServerHost } from "./sessions.ts";
import { type ClaimRow, type Released, type SandboxRow, SandboxStore } from "./store.ts";

/** A full path, and never through a shell, where the job's own `~/.profile` could replace it. */
const CLEAN = "/opt/sandbox/bin/clean";
const CLEAN_LIMIT_MS = 60 * 60_000;
const READ_LIMIT_MS = 20_000;
const REACH_LIMIT_MS = 10_000;
const CHECK_LIMIT_MS = 20_000;
const JOB_MAX = 60;

/** Where a sandbox's previews are: behind the login, and counted from 1. */
const previewAddress = (number: number) => `https://sandbox-pi-${number + 1}.jwnwilson.co.uk`;

const WAIT_MAX_MS = 24 * 60 * 60_000;
const WAITS_MAX = 50;

/** With its project's ID, because not every reader may see the name. */
const ShownSession = obj({
	id: WorkspaceId,
	name: str(),
	parent: WorkspaceId,
	by: str(),
	isTask: bool(),
	since: int(),
});
export type ShownSession = Static<typeof ShownSession>;
const ShownSandbox = obj({ name: str(), state: SandboxState, address: str(), sessions: arr(ShownSession) });
/** The last look, with every session's name. `at` makes each one new. */
export const Shown = obj({
	at: int(),
	item: str(),
	sandboxes: arr(ShownSandbox),
	waiting: arr(ShownSession),
	tasks: WaitingTasks,
});
export type Shown = Static<typeof Shown>;
export const NOTHING: Shown = { at: 0, item: "", sandboxes: [], waiting: [], tasks: [] };

export type KeeperOptions = {
	readonly host: () => ServerHost;
	readonly machines: () => MachineKeep;
	/** What the deploy reads. */
	readonly statusFile: () => string;
	readonly show: (shown: Shown) => void;
	readonly log: (line: string) => void;
	/** Ends what still runs. */
	readonly signal: AbortSignal;
};

/** `used`: a session came back just before it began. */
type Outcome = "cleaned" | "failed" | "used";
/** A `clean` under way, or one that ended since the last look. */
type Run = { readonly stop: AbortController; readonly outcome?: Outcome };
/** `there`: every session in a sandbox, also those that don't have it. */
type Seeing = Sight & { readonly there: readonly UsedBy[] };
type Decided = { readonly sandbox: SeenSandbox; readonly row: SandboxRow; readonly next: Next };
/** Which sandbox each machine is. */
type Places = ReadonlyMap<MachineId, string>;
type Keys = ReadonlyMap<string, string | null>;

export class SandboxKeeper {
	readonly #options: KeeperOptions;
	readonly #runs = new Map<string, Run>();
	#last: { readonly shown: Shown; readonly keys: Keys } = { shown: NOTHING, keys: new Map() };
	#looking: Promise<void> = Promise.resolve();
	#places: Places = new Map();
	#tasks: readonly WaitingTask[] = [];

	constructor(options: KeeperOptions) {
		this.#options = options;
	}

	/** Looks once, after any look under way, and starts what is due. It never throws, or waits for a `clean`. */
	look(now: number): Promise<void> {
		const { log } = this.#options;
		// Only an error's type, because its words could be anything
		this.#looking = this.#looking
			.then(() => this.#lookOnce(now))
			.catch((error: unknown) => {
				log(`Could not look at the sandboxes: ${typeOf(error)}`);
				return this.#tellUnknown(now);
			})
			.catch((error: unknown) => log(`Could not tell the sandboxes' states: ${typeOf(error)}`));
		return this.#looking;
	}

	/** Whether this session may use this machine now. It throws if it can't tell. */
	async claim(machine: MachineId, session: WorkspaceId, context: Context): Promise<Claimed> {
		// A machine that was added since the last look, or isn't a sandbox
		if (!this.#places.has(machine)) await this.#see(this.#within(READ_LIMIT_MS));
		const name = this.#places.get(machine);
		if (name === undefined) return { granted: true };
		// A session that was there first goes first, though it never asked
		const holder = await this.#host.root((ctx) => claimOf(name, ctx), context);
		if (holder === undefined) await this.#see(this.#within(READ_LIMIT_MS));
		return this.#host.root(async (ctx) => {
			const store = await ctx.get(SandboxStore, {});
			const answer = await store.claim({ name, session }, ctx);
			if (answer === "granted") return { granted: true };
			const isOther = (one: { readonly name: string }) => answer === "taken" || one.name !== name;
			const free = (await this.#free(ctx)).filter(isOther);
			if (free.length === 0) await store.wait({ session }, ctx);
			return { granted: false, sandbox: name, reason: answer, free };
		}, context);
	}

	/** Shows these tasks as waiting, instead of those before. */
	showTasks(tasks: readonly WaitingTask[]): void {
		if (isDeepStrictEqual(tasks, this.#tasks)) return;
		this.#tasks = tasks;
		this.#last = { ...this.#last, shown: { ...this.#last.shown, tasks: [...tasks] } };
		this.#options.show(this.#last.shown);
	}

	/** Takes a sandbox from this session, and starts to clean it. */
	async takeBack(name: string, session: WorkspaceId, context: Context): Promise<Released> {
		// After any look under way, which would save what it read before
		const released = this.#looking.then(() =>
			this.#host.root(
				async (ctx) => (await ctx.get(SandboxStore, {})).takeBack({ name, session }, ctx),
				this.#within(READ_LIMIT_MS),
			),
		);
		this.#looking = released.then(
			() => {},
			() => {},
		);
		const answer = await awaitWithContext(released, context);
		// Not waited for, because it can take seconds
		if (answer === "released") void this.look(Date.now());
		return answer;
	}

	/** A sandbox that nobody uses, and the project with its machine. It throws if it can't tell. */
	async free(context: Context): Promise<{ readonly place: WorkspaceId; readonly machine: MachineId } | undefined> {
		// First, because a session that came since the last look has it now
		const sight = await this.#see(this.#within(READ_LIMIT_MS));
		const [one] = await this.#host.root((ctx) => this.#free(ctx), context);
		return sight === undefined || one === undefined ? undefined : { place: sight.place, machine: one.machine };
	}

	/** Answers with the machine's home folder. */
	makeFolder(machine: MachineId, folder: string, context: Context): Promise<string> {
		return this.#host.root(async (ctx) => {
			const place = (await readSight(ctx))?.place;
			const reached = place && (await this.#reach(place, machine, ctx));
			if (!reached || !(await hasWorked(reached, ["/bin/mkdir", "-p", folder], ctx))) {
				throw new Error("The folder could not be made");
			}
			return reached.home;
		}, context);
	}

	/** Those that were free at the last look, and that nobody claimed since. */
	async #free(ctx: ServerCtx) {
		const free = this.#last.shown.sandboxes.filter(({ state }) => state === "free");
		const found = await Promise.all(
			free.map(async ({ name }) => ((await claimOf(name, ctx)) === undefined ? this.#named(name) : [])),
		);
		return found.flat();
	}

	/** One machine for this sandbox. */
	#named(name: string) {
		return [...this.#places]
			.filter(([, place]) => place === name)
			.slice(0, 1)
			.map(([machine]) => ({ name, machine }));
	}

	/**
	 * What there is now. Only the session that claimed a sandbox uses it: others there wait until it is cleaned. One
	 * that nobody claimed goes to the session that is there longest, but not to one that the owner took it from.
	 */
	async #see(context: Context): Promise<Seeing | undefined> {
		const sight = await this.#host.root(async (ctx) => {
			const found = await readSight(ctx);
			if (found === undefined) return undefined;
			const sandboxes = await Promise.all(
				found.sandboxes.map(async (sandbox) => {
					const claim = (await claimOf(sandbox.name, ctx)) ?? (await claimForOldest(sandbox, ctx));
					const sessions = sandbox.sessions.filter(({ id }) => id === claim?.session);
					return { ...sandbox, sessions };
				}),
			);
			return { ...found, sandboxes, there: found.sandboxes.flatMap(({ sessions }) => sessions) };
		}, context);
		const places = sight?.sandboxes.flatMap(({ name, machines }) => machines.map((one) => [one, name] as const));
		this.#places = new Map(places);
		return sight;
	}

	async #lookOnce(now: number): Promise<void> {
		const sight = await this.#see(this.#within(READ_LIMIT_MS));
		if (sight === undefined) return this.#tell({ ...NOTHING, at: now }, new Map());
		// First, because the rest can take seconds
		for (const { name, sessions } of sight.sandboxes) if (sessions.length > 0) this.#runs.get(name)?.stop.abort();
		const decided = await Promise.all(sight.sandboxes.map((sandbox) => this.#decide(sight.place, sandbox, now)));
		const keys = new Map(sight.sandboxes.map(({ name, publicKey }) => [name, publicKey]));
		const sessions = await this.#describe(decided, sight, now);
		await this.#tell({ at: now, item: sight.item, ...sessions, tasks: [...this.#tasks] }, keys);
		for (const one of decided) if (one.next.shouldClean) this.#startCleaning(sight, one);
	}

	/** Who uses the sandboxes and who waits for one, for people to read. */
	#describe(
		decided: readonly Decided[],
		{ there }: Seeing,
		now: number,
	): Promise<Pick<Shown, "sandboxes" | "waiting">> {
		return this.#host.root(async (ctx) => {
			const store = await ctx.get(SandboxStore, {});
			const describe = async (session: UsedBy, since: number): Promise<ShownSession> => ({
				...session,
				...(await this.#starterOf(session.id, ctx)),
				since,
			});
			const sandboxes = decided.map(async ({ sandbox: { name, number, sessions }, next: { state } }) => {
				const since = (await claimOf(name, ctx))?.since ?? 0;
				const users = await Promise.all(sessions.map((session) => describe(session, since)));
				return { name, state, address: previewAddress(number), sessions: users };
			});
			const waits = (await store.waits.all.page({}, WAITS_MAX, ctx)).items;
			const waiting = waits.map(async ({ session: id, since }) => {
				const session = there.find((one) => one.id === id);
				if (session !== undefined && now - since < WAIT_MAX_MS) return [await describe(session, since)];
				// Archived, moved elsewhere or forgotten
				await store.endWait({ session: id }, ctx);
				return [];
			});
			const oldestFirst = (await Promise.all(waiting)).flat().sort((one, other) => one.since - other.since);
			return { sandboxes: await Promise.all(sandboxes), waiting: oldestFirst };
		}, this.#within(READ_LIMIT_MS));
	}

	/** Nobody if it can't tell, because the sandboxes work without it. */
	async #starterOf(session: WorkspaceId, ctx: ServerCtx): ReturnType<typeof starterOf> {
		try {
			return await starterOf(session, ctx);
		} catch (error) {
			this.#options.log(`Could not tell who started a session: ${typeOf(error)}`);
			return { by: "", isTask: false };
		}
	}

	async #decide(place: WorkspaceId, sandbox: SeenSandbox, now: number): Promise<Decided> {
		const { name, sessions } = sandbox;
		const run = this.#runs.get(name);
		const { row: found, isClaimed } = await this.#host.root(async (ctx) => {
			const store = await ctx.get(SandboxStore, {});
			const row = (await store.sandboxes.one.page({ name }, 1, ctx)).items[0];
			return { row, isClaimed: (await claimOf(name, ctx)) !== undefined };
		}, this.#within(READ_LIMIT_MS));
		const remembered = learned(found ?? NEW, run, now);
		const before = isClaimed ? claimed(remembered) : remembered;
		const decided = next(await this.#ask(place, sandbox, before, now), before, now);
		const row = { name, ...decided.remember, job: sessions.at(-1)?.name ?? found?.job ?? "" };
		// Before anybody hears of it, so that a restart never forgets that it is dirty
		if (!isDeepStrictEqual(row, found)) {
			const limited = this.#within(READ_LIMIT_MS);
			await this.#host.root(async (ctx) => {
				const store = await ctx.get(SandboxStore, {});
				// First, while nobody can claim it: after the save, this could be the next session's claim
				if (decided.state === "free" && found?.isCleaning) await store.unclaim({ name }, ctx);
				return store.save(row, ctx);
			}, limited);
		}
		if (run?.outcome !== undefined) this.#runs.delete(name);
		return { sandbox, row, next: decided };
	}

	async #ask(place: WorkspaceId, sandbox: SeenSandbox, before: Remembered, now: number): Promise<Seen> {
		const sessions = sandbox.sessions.map(({ id }) => id);
		const run = this.#runs.get(sandbox.name);
		// Its `clean` still runs there, and may leave it too busy to answer
		if (run !== undefined && run.outcome === undefined) return { sessions, isReachable: true };
		try {
			const isReachable = await this.#run(place, sandbox, ["/bin/true"], this.#within(REACH_LIMIT_MS));
			if (!isReachable || !needsCheck(before, now)) return { sessions, isReachable };
			const isClean = await this.#run(place, sandbox, [CLEAN, "--check"], this.#within(CHECK_LIMIT_MS));
			return { sessions, isReachable, isClean };
		} catch {
			// Not logged at every look: the sandbox's state says it
			return { sessions, isReachable: false };
		}
	}

	#startCleaning(sight: Sight, decided: Decided): void {
		const { name } = decided.sandbox;
		if (this.#runs.has(name)) return;
		const { log } = this.#options;
		const stop = new AbortController();
		this.#runs.set(name, { stop });
		this.#clean(sight, decided, stop.signal)
			.catch((error: unknown): Outcome => {
				log(`Cleaning ${name} stopped: ${typeOf(error)}`);
				return "failed";
			})
			.then((outcome) => {
				log(`Cleaning ${name}: ${outcome}`);
				this.#runs.set(name, { stop, outcome });
			});
	}

	async #clean({ place }: Sight, { sandbox, row }: Decided, stop: AbortSignal): Promise<Outcome> {
		// Again, because a session may have come back since the look
		const now = await this.#see(this.#within(READ_LIMIT_MS, stop));
		const same = now?.sandboxes.find(({ name }) => name === sandbox.name);
		if (now?.place !== place || same?.machine !== sandbox.machine) return "failed";
		if (same.sessions.length > 0) return "used";
		const command = [CLEAN, jobName(row.job)];
		const isDone = await this.#run(place, sandbox, command, this.#within(CLEAN_LIMIT_MS, stop));
		return isDone ? "cleaned" : "failed";
	}

	/** Whether this command worked there. It throws if the machine can't be reached. */
	#run(place: WorkspaceId, { machine }: SeenSandbox, command: readonly string[], context: Context): Promise<boolean> {
		return this.#host.root(async (ctx) => {
			const reached = await this.#reach(place, machine, ctx);
			return reached !== undefined && hasWorked(reached, command, ctx);
		}, context);
	}

	async #reach(place: WorkspaceId, machine: MachineId, ctx: ServerCtx): Promise<MachineHost | undefined> {
		return reachMachine(await ctx.get(Things, {}), this.#options.machines(), place, machine, ctx);
	}

	async #tell(shown: Shown, keys: Keys): Promise<void> {
		this.#last = { shown, keys };
		this.#options.show(shown);
		const sandboxes = shown.sandboxes.map(({ name, state }) => ({ name, state, publicKey: keys.get(name) ?? null }));
		await replaceFile(this.#options.statusFile(), `${JSON.stringify({ sandboxes })}\n`);
	}

	/** Nothing is known, so nothing is free. */
	#tellUnknown(now: number): Promise<void> {
		const { shown, keys } = this.#last;
		const sandboxes = shown.sandboxes.map((one) => ({ ...one, state: "unreachable" as const }));
		return this.#tell({ ...shown, at: now, sandboxes }, keys);
	}

	get #host(): ServerHost {
		return this.#options.host();
	}

	#within(ms: number, ...others: readonly AbortSignal[]): Context {
		const signals = [this.#options.signal, AbortSignal.timeout(ms), ...others];
		return withAbortSignal(AbortSignal.any(signals), BACKGROUND_CONTEXT);
	}
}

async function hasWorked({ env }: MachineHost, command: readonly string[], ctx: ServerCtx): Promise<boolean> {
	const result = await env.exec(command, undefined, ctx);
	return result.ok && result.value.exitCode === 0;
}

/** The session that claimed this sandbox. */
async function claimOf(name: string, ctx: ServerCtx): Promise<ClaimRow | undefined> {
	const store = await ctx.get(SandboxStore, {});
	return (await store.claims.one.page({ name }, 1, ctx)).items[0];
}

async function claimForOldest({ name, sessions }: SeenSandbox, ctx: ServerCtx): Promise<ClaimRow | undefined> {
	const store = await ctx.get(SandboxStore, {});
	const waiting = await Promise.all(
		sessions.map(async ({ id }) => {
			const [taken] = (await store.releases.one.page({ name, session: id }, 1, ctx)).items;
			return taken === undefined ? [id] : [];
		}),
	);
	// By age, because IDs start with the time
	const [oldest] = waiting.flat().sort();
	if (oldest === undefined) return undefined;
	await store.claim({ name, session: oldest }, ctx);
	return claimOf(name, ctx);
}

/** What is remembered, with what a `clean` that ended since then changes about it. */
function learned(before: Remembered, run: Run | undefined, now: number): Remembered {
	if (run?.outcome === "used") return { isDirty: true, quietSince: null, isCleaning: false };
	return run?.outcome === "cleaned" && !run.stop.signal.aborted ? cleaned(now) : before;
}

/** A session's name as `clean` takes it. */
function jobName(name: string): string {
	const words = name.toLowerCase().replace(/[^a-z0-9]+/g, "-");
	return words.slice(0, JOB_MAX).replace(/^-|-$/g, "") || "job";
}

function typeOf(error: unknown): string {
	return error instanceof Error ? error.name : typeof error;
}

/** In one step, so that nobody reads half a file. */
async function replaceFile(path: string, text: string): Promise<void> {
	await mkdir(dirname(path), { recursive: true });
	const draft = `${path}.${randomUUID()}`;
	try {
		await writeFile(draft, text);
		await rename(draft, path);
	} finally {
		await rm(draft, { force: true });
	}
}
