// Looks at the sandboxes, cleans the ones that are due, and tells what it found. The rules are in `occupancy.ts`.
import { randomUUID } from "node:crypto";
import { mkdir, rename, rm, writeFile } from "node:fs/promises";
import { dirname } from "node:path";
import { isDeepStrictEqual } from "node:util";
import {
	arr,
	BACKGROUND_CONTEXT,
	type Context,
	int,
	obj,
	type Static,
	str,
	type WorkspaceId,
	withAbortSignal,
} from "@earendil-works/pi-roam/v1";
import { Things } from "@earendil-works/pi-roam/v1/server";
import { type MachineKeep, reachMachine } from "@earendil-works/pi-roam/v1/server/environments";
import { Sandbox } from "./contract.ts";
import { cleaned, NEW, type Next, needsCheck, next, type Remembered, type Seen } from "./occupancy.ts";
import { readSight, type SeenSandbox, type Sight } from "./sandbox-sight.ts";
import type { ServerHost } from "./sessions.ts";
import { type SandboxRow, SandboxStore } from "./store.ts";

/** A full path, and never through a shell, where the job's own `~/.profile` could replace it. */
const CLEAN = "/opt/sandbox/bin/clean";
const CLEAN_LIMIT_MS = 60 * 60_000;
const READ_LIMIT_MS = 20_000;
const REACH_LIMIT_MS = 10_000;
const CHECK_LIMIT_MS = 20_000;
const JOB_MAX = 60;

/** Where a sandbox's previews are: behind the login, and counted from 1. */
const previewAddress = (number: number) => `https://sandbox-pi-${number + 1}.jwnwilson.co.uk`;

/** The last look, with every session's name. `at` makes each one new. */
export const Shown = obj({ at: int(), item: str(), sandboxes: arr(Sandbox) });
export type Shown = Static<typeof Shown>;
export const NOTHING: Shown = { at: 0, item: "", sandboxes: [] };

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
type Decided = { readonly sandbox: SeenSandbox; readonly row: SandboxRow; readonly next: Next };
type Keys = ReadonlyMap<string, string | null>;

export class SandboxKeeper {
	readonly #options: KeeperOptions;
	readonly #runs = new Map<string, Run>();
	#last: { readonly shown: Shown; readonly keys: Keys } = { shown: NOTHING, keys: new Map() };
	#looking: Promise<void> = Promise.resolve();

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

	async #lookOnce(now: number): Promise<void> {
		const sight = await this.#host.root(readSight, this.#within(READ_LIMIT_MS));
		if (sight === undefined) return this.#tell({ ...NOTHING, at: now }, new Map());
		// First, because the rest can take seconds
		for (const { name, sessions } of sight.sandboxes) if (sessions.length > 0) this.#runs.get(name)?.stop.abort();
		const decided = await Promise.all(sight.sandboxes.map((sandbox) => this.#decide(sight.place, sandbox, now)));
		const keys = new Map(sight.sandboxes.map(({ name, publicKey }) => [name, publicKey]));
		await this.#tell({ at: now, item: sight.item, sandboxes: decided.map(shownOf) }, keys);
		for (const one of decided) if (one.next.shouldClean) this.#startCleaning(sight, one);
	}

	async #decide(place: WorkspaceId, sandbox: SeenSandbox, now: number): Promise<Decided> {
		const { name, sessions } = sandbox;
		const run = this.#runs.get(name);
		const found = await this.#host.root(async (ctx) => {
			const store = await ctx.get(SandboxStore, {});
			return (await store.sandboxes.one.page({ name }, 1, ctx)).items[0];
		}, this.#within(READ_LIMIT_MS));
		const before = learned(found ?? NEW, run, now);
		const decided = next(await this.#see(place, sandbox, before, now), before, now);
		const row = { name, ...decided.remember, job: sessions.at(-1)?.name ?? found?.job ?? "" };
		// Before anybody hears of it, so that a restart never forgets that it is dirty
		if (!isDeepStrictEqual(row, found)) {
			const limited = this.#within(READ_LIMIT_MS);
			await this.#host.root(async (ctx) => (await ctx.get(SandboxStore, {})).save(row, ctx), limited);
		}
		if (run?.outcome !== undefined) this.#runs.delete(name);
		return { sandbox, row, next: decided };
	}

	async #see(place: WorkspaceId, sandbox: SeenSandbox, before: Remembered, now: number): Promise<Seen> {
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
		const now = await this.#host.root(readSight, this.#within(READ_LIMIT_MS, stop));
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
			const things = await ctx.get(Things, {});
			const reached = await reachMachine(things, this.#options.machines(), place, machine, ctx);
			const result = await reached?.env.exec(command, undefined, ctx);
			return result?.ok === true && result.value.exitCode === 0;
		}, context);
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

/** What is remembered, with what a `clean` that ended since then changes about it. */
function learned(before: Remembered, run: Run | undefined, now: number): Remembered {
	if (run?.outcome === "used") return { isDirty: true, quietSince: null, isCleaning: false };
	return run?.outcome === "cleaned" && !run.stop.signal.aborted ? cleaned(now) : before;
}

function shownOf({ sandbox, next: { state } }: Decided): Sandbox {
	const { name, number, sessions } = sandbox;
	return { name, state, address: previewAddress(number), sessions: [...sessions] };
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
