// Says for which project and person the tokens were used. The Usage plugin counts them, and only knows the session.
import {
	type Context,
	type PersonId,
	reportError,
	until,
	Workspace,
	type WorkspaceId,
	withAbortSignal,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Things } from "@earendil-works/pi-roam/v1/server";
import type { Breakdown, UsageRow } from "./contract.ts";
import { starterOf } from "./sandbox-sight.ts";
import type { ServerCtx, ServerHost } from "./sessions.ts";
import { type Counted, KEPT_DAYS, readLedger } from "./usage-ledger.ts";
import { type Remembered, UsageStore } from "./usage-store.ts";

/** A refused hold never answers. */
const READ_LIMIT_MS = 10_000;
const PAGE = 500;
const AT_ONCE = 10;

type Known = ReadonlyMap<string, Remembered>;
const limited = (context: Context) => withAbortSignal(AbortSignal.timeout(READ_LIMIT_MS), context);

/** Notes the project and starter of every live session in the ledger, and forgets those that are no longer in it. */
export async function rememberSessions(host: ServerHost, dataDir: string, context: Context): Promise<void> {
	const ledger = readLedger(dataDir, KEPT_DAYS);
	if (ledger === undefined) return;
	const ids = new Set(ledger.counted.map(({ session }) => session));
	const known = await host.root(readKnown, limited(context));
	const live = await host.root((ctx) => liveOf([...ids], ctx), limited(context));
	// One that is archived meanwhile fails alone
	const note = (id: WorkspaceId) =>
		host
			.root((ctx) => remember(id, known.get(id), ctx), limited(context))
			.catch((error: unknown) => reportError("Usage: could not read a session's project", error, context));
	const waiting = [...live];
	while (waiting.length > 0) await Promise.all(waiting.splice(0, AT_ONCE).map(note));
	await host.root(async (ctx) => {
		const store = await ctx.get(UsageStore, {});
		const gone = [...known.keys()].filter((session) => !ids.has(session));
		await Promise.all(gone.map((session) => store.forget({ session }, ctx)));
	}, limited(context));
}

async function remember(id: WorkspaceId, before: Remembered | undefined, ctx: ServerCtx): Promise<void> {
	const info = await until((await ctx.get(Workspace, { workspace: id })).info, () => true, ctx);
	if (!info.present || info.parent === null) return;
	const pi = await (await ctx.get(Things, {})).pi({}, ctx);
	const isLoose = info.parent === pi;
	const above = isLoose
		? undefined
		: await until((await ctx.get(Workspace, { workspace: info.parent })).info, () => true, ctx);
	const { by, person, isTask } = await starterOf(id, ctx);
	const isPerson = !isTask && person !== "";
	// Who started it never changes, but Pi Roam no longer tells once their role in it is changed or they are removed
	const starter =
		before && !isTask && !isPerson
			? { isTask: before.isTask, person: before.person, personName: before.personName }
			: { isTask, person: isPerson ? person : "", personName: isPerson ? by : "" };
	const row: Remembered = {
		session: id,
		name: info.name,
		project: isLoose ? "" : info.parent,
		projectName: above?.name ?? "",
		...starter,
	};
	const isSame = before && Object.entries(row).every(([name, value]) => before[name as keyof Remembered] === value);
	if (!isSame) await (await ctx.get(UsageStore, {})).save(row, ctx);
}

/** What was used in the last `days` days, or nothing without the Usage plugin or for a reader who may not know it. */
export async function breakdownFor(
	reader: PersonId,
	days: Breakdown["days"],
	{ host, dataDir }: { readonly host: ServerHost; readonly dataDir: string },
	context: Context,
): Promise<Breakdown | null> {
	const ledger = readLedger(dataDir, days);
	if (ledger === undefined || !(await canOpenAll(reader, host, context))) return null;
	const { counted, misses, lastDay } = ledger;
	const ids = [...new Set(counted.map(({ session }) => session))];
	const readAll = async (ctx: ServerCtx) => [await readKnown(ctx), await liveOf(ids, ctx)] as const;
	let [known, live] = await host.root(readAll, limited(context));
	if ([...live].some((id) => !known.has(id))) {
		// Used since the last look
		await rememberSessions(host, dataDir, context);
		[known, live] = await host.root(readAll, limited(context));
	}
	const names = namesIn(known, live);
	return { days, lastDay, rows: counted.map((one) => rowOf(one, known, live, names)), misses: [...misses] };
}

/**
 * Whether they are an administrator of the whole Pi Roam, who can open every project, Private ones too. Someone can also
 * be one of the Usage item alone, and must not get the names.
 */
async function canOpenAll(person: PersonId, host: ServerHost, context: Context): Promise<boolean> {
	const pi = await host.root(async (ctx) => (await ctx.get(Things, {})).pi({}, ctx), limited(context));
	return host.root(
		async (ctx) => withTicks(await ctx.get(Workspace, { workspace: pi }), "share") !== undefined,
		limited(context),
		{ principal: { kind: "person", person, name: "" } },
	);
}

/** What projects and people are called now. An archived session keeps the names it had, so the live ones come last. */
function namesIn(known: Known, live: ReadonlySet<string>): ReadonlyMap<string, string> {
	const rows = [...known.values()];
	const archivedFirst = [
		...rows.filter((row) => !live.has(row.session)),
		...rows.filter((row) => live.has(row.session)),
	];
	return new Map(
		archivedFirst.flatMap(({ project, projectName, person, personName }) => [
			[project, projectName] as const,
			[person, personName] as const,
		]),
	);
}

function rowOf(
	counted: Counted,
	known: Known,
	live: ReadonlySet<string>,
	names: ReadonlyMap<string, string>,
): UsageRow {
	const { session } = counted;
	const row = { ...counted, days: [...counted.days] };
	const found = known.get(session);
	if (found === undefined) {
		return { ...row, name: "", isOpen: false, project: { kind: "unknown" }, starter: { kind: "unknown" } };
	}
	const { name, project, projectName, isTask, person, personName } = found;
	return {
		...row,
		name,
		isOpen: live.has(session),
		project:
			project === "" ? { kind: "none" } : { kind: "known", id: project, name: names.get(project) ?? projectName },
		starter: person
			? { kind: "person", id: person, name: names.get(person) ?? personName }
			: { kind: isTask ? "task" : "other" },
	};
}

async function readKnown(ctx: ServerCtx): Promise<Known> {
	const { sessions } = await ctx.get(UsageStore, {});
	const read = async (after?: string): Promise<readonly Remembered[]> => {
		const { items, next } = await sessions.all.page({}, PAGE, ctx, after === undefined ? {} : { after });
		return next === undefined ? items : [...items, ...(await read(next))];
	};
	return new Map((await read()).map((row) => [row.session, row]));
}

/** Those that are neither archived nor deleted. */
async function liveOf(ids: readonly string[], ctx: ServerCtx): Promise<ReadonlySet<WorkspaceId>> {
	const things = await ctx.get(Things, {});
	const found = await things.archivedOf({ workspaces: ids as WorkspaceId[] }, ctx);
	return new Set(found.filter(({ archived }) => !archived).map(({ workspace }) => workspace));
}
