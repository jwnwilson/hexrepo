// Reads from Pi Roam which sandboxes there are, and which sessions use each. It changes nothing, and decides nothing.
import {
	type Ctx,
	callerKeyOf,
	idOf,
	type PersonId,
	PI_WORKSPACE,
	type PiRoamPrincipal,
	SelectionList,
	type SelectionRow,
	type SessionId,
	ShareList,
	type ThingId,
	ThingsList,
	until,
	type WorkspaceId,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { OwnerAccess, RolePersons, Things } from "@earendil-works/pi-roam/v1/server";
import { AgentKind, SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import { SshHost, type SshHostId } from "@earendil-works/pi-roam/v1/ssh";
import { SandboxesKind } from "./contract.ts";
import { tasksPlugin } from "./plugin.ts";
import { ConversationStore, SandboxStore } from "./store.ts";

type ServerCtx = Ctx<PiRoamPrincipal>;
export type UsedBy = { readonly id: WorkspaceId; readonly name: string; readonly parent: WorkspaceId };
export type SeenSandbox = {
	readonly name: string;
	readonly number: number;
	readonly machine: SshHostId;
	/** Every machine with its address, this one too. */
	readonly machines: readonly SshHostId[];
	/** Pi Roam's own key for it, or `null` if it signs in another way. */
	readonly publicKey: string | null;
	readonly sessions: readonly UsedBy[];
};
/** The owner's item, the project it is in, and the sandboxes there. */
export type Sight = { readonly item: ThingId; readonly place: WorkspaceId; readonly sandboxes: readonly SeenSandbox[] };

/** As the cluster names them. */
export const sandboxName = (number: number): string => `sandbox-${number}`;
const ADDRESS = /^sandbox-(0|[1-9]\d{0,3})\.sandbox$/;

export const Items = tasksPlugin.selection("sandboxes-items", {
	kinds: [SandboxesKind],
	depth: "everything",
	sort: [],
});
/** Live sessions, not archived ones. */
export const Sessions = tasksPlugin.selection("sandboxes-sessions", {
	kinds: [SessionWorkspace],
	depth: "everything",
	sort: [],
});

/** What there is now, or nothing if the owner made no item. It throws if it can't read all of it. */
export async function readSight(ctx: ServerCtx): Promise<Sight | undefined> {
	const found = await ownersItem(ctx);
	if (found === undefined) return undefined;
	const machines = await machinesIn(found.place, ctx);
	const sessions = await sessionsBelow(found.place, ctx);
	const names = [...new Set(machines.map(({ name }) => name))].sort();
	const sandboxes = names.map((name) => {
		// The same address twice is still one sandbox
		const same = machines.filter((one) => one.name === name);
		const usedBy = sessions.filter(({ machines: used }) => same.some(({ machine }) => used.has(machine)));
		const all = same.map(({ machine }) => machine);
		return { ...same[0]!, machines: all, sessions: usedBy.map(({ machines: _, ...one }) => one) };
	});
	return { ...found, sandboxes };
}

/** The oldest item that an owner made, in a project where only owners can add machines. */
async function ownersItem(ctx: ServerCtx): Promise<Pick<Sight, "item" | "place"> | undefined> {
	const store = await ctx.get(SandboxStore, {});
	// By age, because IDs start with the time
	for (const { row, parent } of await rowsOf(Items.name, PI_WORKSPACE, ctx)) {
		const item = row as string as ThingId;
		const [maker] = (await store.makers.one.page({ thing: item }, 1, ctx)).items;
		if (maker === undefined || !(await isOwner(maker.person, ctx))) continue;
		if (!(await canOthersAdd(parent, ctx))) return { item, place: parent };
	}
	return undefined;
}

export async function isOwner(person: PersonId, ctx: ServerCtx): Promise<boolean> {
	const access = await ctx.get(OwnerAccess, { callerKey: callerKeyOf({ kind: "person", person }) });
	return until(access.owner, () => true, ctx);
}

/** Whether someone else could add a machine with a sandbox's address, and so get their key into a sandbox. */
async function canOthersAdd(place: WorkspaceId, ctx: ServerCtx): Promise<boolean> {
	const things = await ctx.get(Things, {});
	const persons = await until((await ctx.get(RolePersons, { workspace: place })).persons, () => true, ctx);
	const answers = await Promise.all(
		persons.map(async (person) => {
			const callerKey = callerKeyOf({ kind: "person", person });
			const answer = await things.answerOf({ workspace: place, thing: place, callerKey }, ctx);
			return answer?.makes?.includes(SshHost.name) === true && !(await isOwner(person, ctx));
		}),
	);
	return answers.includes(true);
}

/** Only those that live in the project itself, not in one inside it. */
async function machinesIn(
	place: WorkspaceId,
	ctx: ServerCtx,
): Promise<readonly Omit<SeenSandbox, "machines" | "sessions">[]> {
	const { list } = await ctx.get(ThingsList, { workspace: place, kind: SshHost.name, from: "here" });
	const { rows } = await until(list, () => true, ctx);
	const found = await Promise.all(
		rows.map(async (row) => {
			const machine = idOf(SshHost, row)!;
			const host = withTicks(await ctx.get(SshHost.contract, { workspace: place, thing: machine }), "edit");
			if (host === undefined) throw new Error("The server may not read this machine");
			const number = ADDRESS.exec((await until(host.address, () => true, ctx)).host)?.[1];
			if (number === undefined) return [];
			const signIn = await until(host.signIn, () => true, ctx);
			const publicKey = signIn.kind === "managed" ? signIn.publicKey : null;
			return [{ name: sandboxName(Number(number)), number: Number(number), machine, publicKey }];
		}),
	);
	return found.flat().sort((one, other) => (one.machine < other.machine ? -1 : 1));
}

async function sessionsBelow(place: WorkspaceId, ctx: ServerCtx) {
	const rows = await rowsOf(Sessions.name, place, ctx);
	return Promise.all(
		rows.map(async ({ row, name, parent }) => {
			const id = row as string as WorkspaceId;
			return { id, name, parent, machines: await machinesOf(id, ctx) };
		}),
	);
}

export type Starter = { readonly by: string; readonly person: PersonId | ""; readonly isTask: boolean };

/** The name and ID of the person who started a session, or empty if it wasn't a person, and whether it is for a task. */
export async function starterOf(session: WorkspaceId, ctx: ServerCtx): Promise<Starter> {
	const store = await ctx.get(ConversationStore, {});
	const tasks = await store.rows.ofSession.page({ session: session as string as SessionId }, 1, ctx);
	const { list } = await ctx.get(ShareList, { workspace: session, thing: "" as ThingId });
	const { rows } = await until(list, () => true, ctx);
	// Pi Roam itself gives only the starter a role in the session. Everyone else's comes from its project
	const maker = rows.find(({ party, by, rowHere }) => party.kind === "person" && by.kind === "system" && rowHere);
	const person = maker?.party.kind === "person" ? maker.party.person : "";
	return { by: maker?.name ?? "", person, isTask: tasks.items.length > 0 };
}

/**
 * Every machine that an agent of this session works on, or will. A new session names its machine before it starts.
 * Archived helpers count too, because they can be brought back.
 */
async function machinesOf(session: WorkspaceId, ctx: ServerCtx): Promise<ReadonlySet<string>> {
	const { list } = await ctx.get(ThingsList, { workspace: session, kind: AgentKind.name, from: "" });
	const { rows } = await until(list, (found) => found.rows.length > 0, ctx);
	const agent = await ctx.get(AgentKind.contract, { workspace: session, thing: idOf(AgentKind, rows[0]!)! });
	const own = await until(agent.location, () => true, ctx);
	const settings = (await until(agent.settings, () => true, ctx)).rows;
	const agents = await Promise.all(
		[agent.conversations, agent.subagents, agent.archivedSubagents].map(
			async (list) => (await until(list, () => true, ctx)).rows,
		),
	);
	const others = [...settings, ...agents.flat()].map(({ location }) => location);
	return new Set([own, ...others].flatMap((location) => location?.machine ?? []));
}

/** A selection's rows, all of them: Pi Roam gives them a page at a time. */
async function rowsOf(selection: string, workspace: WorkspaceId, ctx: ServerCtx): Promise<readonly SelectionRow[]> {
	const held = await ctx.get(SelectionList, { screen: selection, selection, workspace });
	// It has pages only while someone follows it
	const followed = await held.list.watch(ctx);
	followed.start(async () => {});
	try {
		while (held.list.value.moreAfter) await held.more(ctx);
		return held.list.value.rows;
	} finally {
		await followed.stop();
	}
}
