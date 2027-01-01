// Answers the task rules' questions about sessions. It decides nothing about a task: the rules are in Python, in
// projects/openhands/src/harness_helper.
import { createHash, randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
import { dirname } from "node:path";
import { setTimeout as pause } from "node:timers/promises";
import {
	type Context,
	type Ctx,
	epochNow,
	type Host,
	idOf,
	type PiRoamPrincipal,
	reportError,
	type SessionId,
	sessionOf,
	ThingsList,
	until,
	Workspace,
	type WorkspaceId,
	withAbortSignal,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { Project } from "@earendil-works/pi-roam/v1/coding";
import { type MachineId, ThisDevice } from "@earendil-works/pi-roam/v1/environments";
import { SessionModels } from "@earendil-works/pi-roam/v1/providers";
import { makeWorkspace, OneThing, Things } from "@earendil-works/pi-roam/v1/server";
import { listOffers } from "@earendil-works/pi-roam/v1/server/providers";
import { nearestDefaults } from "@earendil-works/pi-roam/v1/server/sessions";
import {
	AgentKind,
	type ConversationInfo,
	type ModelChoiceOrNull,
	type RunState,
	SessionControl,
	SessionWorkspace,
} from "@earendil-works/pi-roam/v1/sessions";
import { type Notice, tellOwners } from "./inbox.ts";
import { keyOf } from "./names.ts";
import { tasksPlugin } from "./plugin.ts";
import { Sandboxes } from "./sandboxes.ts";
import { ConversationStore, type Row } from "./store.ts";

export type Answer =
	| { readonly ok: string | boolean | null }
	| { readonly error: "not_found" | "no_sandbox" | "failed" };

export type ServerCtx = Ctx<PiRoamPrincipal>;
export type ServerHost = Pick<Host<PiRoamPrincipal>, "root">;
type Fields = Readonly<Record<string, string>>;
type Kind = { readonly needs: readonly string[]; answer(fields: Fields, ctx: ServerCtx): Promise<Answer> };

/** None is free, or someone else was first. The task waits for another. */
class NoSandbox extends Error {}

const DONE: Answer = { ok: null };
const NOT_FOUND: Answer = { error: "not_found" };
const FAILED: Answer = { error: "failed" };
/** A refused hold never sends a value, and a session's worker may have to start first. */
const ANSWER_LIMIT_MS = 60_000;
/** A session has stopped once nothing ran for this many checks in a row. */
const QUIET_CHECKS = 3;
const QUIET_CHECK_MS = 300;
export const NAME_MAX = 200;
const ARCHIVE_TRIES = 20;
const ARCHIVE_PAUSE_MS = 500;
const UNTITLED = "Untitled task";
/** How far back the last answer may be: Pi Roam's own limit. */
const ENTRIES = 100;
const BY = { kind: "plugin", plugin: tasksPlugin.name } as const;
/** The rules use OpenHands' words. */
const STATUSES: Record<RunState["kind"], string> = {
	busy: "running",
	idle: "finished",
	failed: "error",
	stopped: "paused",
};

/** Pi Roam leaves out what comes with these too: another code, or a bare count. */
const WORDLESS: ReadonlySet<string> = new Set(["orphaned", "turn_limit"]);

const KINDS = new Map<unknown, Kind>([
	["status", { needs: [], answer: async ({ conversation }, ctx) => ({ ok: await status(conversation!, ctx) }) }],
	["start", { needs: ["folder", "text", "title", "project"], answer: start }],
	["sandbox_only", { needs: ["project"], answer: isSandboxOnly }],
	["free_sandbox", { needs: [], answer: hasFreeSandbox }],
	["release", { needs: [], answer: release }],
	["rename", { needs: ["title"], answer: rename }],
	["send", { needs: ["text"], answer: send }],
	["has_message", { needs: ["text", "since"], answer: hasMessage }],
	["stop", { needs: [], answer: stop }],
	["last_message", { needs: [], answer: lastMessage }],
	["failure", { needs: [], answer: failure }],
	["notify", { needs: ["title", "text", "owners", "task", "pull"], answer: notify }],
]);

/** Answers a question as it came from the rules, as the server. It never throws. */
export async function answerQuestion(question: unknown, host: ServerHost, context: Context): Promise<Answer> {
	const { ask, ...fields } = (question ?? {}) as Record<string, unknown>;
	const kind = KINDS.get(ask);
	const needed = ["conversation", ...(kind?.needs ?? [])];
	if (kind === undefined || !needed.every((name) => typeof fields[name] === "string")) return FAILED;
	try {
		// A scope of its own, so that what it holds is let go
		const limited = withAbortSignal(AbortSignal.timeout(ANSWER_LIMIT_MS), context);
		return await host.root((ctx) => kind.answer(fields as Fields, ctx), limited);
	} catch (error) {
		if (error instanceof NoSandbox) return { error: "no_sandbox" };
		reportError(`Agent tasks: could not answer "${ask}"`, error, context);
		return FAILED;
	}
}

/** The session of a conversation, for a page that opens it. */
export async function sessionFor(conversation: string, ctx: ServerCtx): Promise<SessionId | undefined> {
	return (await liveRow(conversation, ctx))?.session;
}

async function findRow(conversation: string, ctx: ServerCtx): Promise<Row | undefined> {
	const store = await ctx.get(ConversationStore, {});
	return (await store.rows.one.page({ conversation }, 1, ctx)).items[0];
}

/** The row, unless its session was archived or deleted. */
async function liveRow(conversation: string, ctx: ServerCtx): Promise<Row | undefined> {
	const row = await findRow(conversation, ctx);
	if (row === undefined) return undefined;
	const things = await ctx.get(Things, {});
	const [found] = await things.archivedOf({ workspaces: [row.session] }, ctx);
	return found?.archived === false ? row : undefined;
}

async function save(row: Row, ctx: ServerCtx): Promise<Row> {
	await (await ctx.get(ConversationStore, {})).save(row, ctx);
	return row;
}

async function status(conversation: string, ctx: ServerCtx): Promise<string | null> {
	const row = await liveRow(conversation, ctx);
	if (!row?.started) return null;
	const { main, all } = await runsOf(row.session, ctx);
	// A helper agent's answer starts another turn of the main one
	if (all.some(isBusy)) return STATUSES.busy;
	// Nothing reported yet: the worker is starting
	return main === undefined ? STATUSES.busy : STATUSES[main.run.kind];
}

const isBusy = ({ run }: ConversationInfo) => run.kind === "busy";

/** What Pi Roam keeps about a session's agents, without starting its worker. */
export async function agentOf(session: SessionId, ctx: ServerCtx) {
	const agents = await ctx.get(ThingsList, { workspace: session, kind: AgentKind.name, from: "" });
	const { rows } = await until(agents.list, (list) => list.rows.length > 0, ctx);
	return ctx.get(AgentKind.contract, { workspace: session, thing: idOf(AgentKind, rows[0]!)! });
}

/** The main agent and its helpers, as the session's worker last reported them. */
async function runsOf(session: SessionId, ctx: ServerCtx) {
	// Not from `SessionControl`, which would start the session's worker, and calls a failed turn idle
	const agent = await agentOf(session, ctx);
	const main = await until(agent.main, (key) => key !== null, ctx);
	const { rows: all } = await until(agent.conversations, () => true, ctx);
	return { main: all.find(({ conversation }) => conversation === main), all };
}

async function start({ conversation, folder, text, title, project, sandbox }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row =
		(await liveRow(conversation!, ctx)) ??
		(await save(
			{
				conversation: conversation!,
				session: await (sandbox ? makeInSandbox : makeHere)(folder!, title!, project!, ctx),
				request: "",
				digest: "",
				sentAt: epochNow(),
				delivered: false,
				started: false,
			},
			ctx,
		));
	await deliver(row, text!, ctx);
	return DONE;
}

async function makeHere(folder: string, title: string, project: string, ctx: ServerCtx): Promise<SessionId> {
	await mkdir(folder, { recursive: true });
	const device = await ctx.get(OneThing, { kind: ThisDevice.name });
	const machine = (await until(device.thing, (id) => id !== "", ctx)) as string as MachineId;
	const pi = await (await ctx.get(Things, {})).pi({}, ctx);
	// Sessions that the owner starts there begin in this folder. Tasks have folders of their own
	const place = await projectCalled(project, pi, { folder: dirname(dirname(folder)) }, ctx);
	return makeSession(place, { machine, folder }, title, ctx);
}

/** Whether the owner disabled This device in this project, as in one that friends are invited to. */
async function isSandboxOnly({ project }: Fields, ctx: ServerCtx): Promise<Answer> {
	const place = await findProject(project!, await (await ctx.get(Things, {})).pi({}, ctx), ctx);
	// A new project gets what Pi Roam gives every project
	if (place === undefined) return { ok: false };
	const { list } = await ctx.get(ThingsList, { workspace: place, kind: ThisDevice.name, from: "" });
	const { rows } = await until(list, () => true, ctx);
	return { ok: !rows.some(({ hidden }) => !hidden) };
}

async function hasFreeSandbox(_fields: Fields, ctx: ServerCtx): Promise<Answer> {
	return { ok: (await (await ctx.get(Sandboxes, {})).free({}, ctx)) !== null };
}

/** In a free sandbox, which is this session's from then on, and in a project beside the sandboxes. */
async function makeInSandbox(folder: string, title: string, project: string, ctx: ServerCtx): Promise<SessionId> {
	const sandboxes = await ctx.get(Sandboxes, {});
	const free = await sandboxes.free({}, ctx);
	if (free === null) throw new NoSandbox();
	const { place: above, machine } = free;
	// First, because Pi Roam only takes a folder that is there
	const home = await sandboxes.makeFolder({ machine, folder }, ctx);
	// The project starts in the home folder, because cleaning moves every folder inside it away
	const place = await projectCalled(project, above, { folder: home, machine }, ctx);
	const session = await makeSession(place, { machine, folder }, title, ctx);
	try {
		const answer = await sandboxes.claim({ machine, session: session as string as WorkspaceId }, ctx);
		if (!answer.granted) throw new NoSandbox();
		return session;
	} catch (error) {
		// Or it would keep the sandbox, and nobody would know of it
		await archive(session, place, ctx);
		throw error;
	}
}

/** Archives a session, which frees its sandbox. */
async function release({ conversation }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await liveRow(conversation!, ctx);
	if (row === undefined) return NOT_FOUND;
	const { parent } = await until((await ctx.get(Workspace, { workspace: row.session })).info, () => true, ctx);
	if (parent === null) return NOT_FOUND;
	await archive(row.session, parent, ctx);
	return DONE;
}

export async function archive(session: SessionId, parent: WorkspaceId, ctx: ServerCtx): Promise<void> {
	const place = withTicks(await ctx.get(Workspace, { workspace: parent }), "move");
	if (place === undefined) throw new Error("The server may not archive a session here");
	for (let left = ARCHIVE_TRIES; ; left--) {
		try {
			await place.archiveWorkspace({ workspace: session, archived: true }, ctx);
			return;
		} catch (error) {
			// Refused while Pi Roam is still making the session, and nothing tells when it's done
			if (left <= 1) throw error;
			await pause(ARCHIVE_PAUSE_MS, undefined, { signal: ctx.abortSignal });
		}
	}
}

async function makeSession(
	place: WorkspaceId,
	location: { readonly machine: MachineId; readonly folder: string },
	title: string,
	ctx: ServerCtx,
): Promise<SessionId> {
	const { workspace } = await makeWorkspace(
		await ctx.get(Things, {}),
		SessionWorkspace,
		{
			workspace: place,
			name: nameOf(title),
			by: BY,
			input: { location: { kind: "folder", location }, model: await modelIn(place, ctx) },
		},
		ctx,
	);
	return sessionOf(workspace);
}

/** The project's own model. Pi's default if it has none, or one that is gone: a project keeps what it was made with. */
export async function modelIn(project: WorkspaceId, ctx: ServerCtx): Promise<ModelChoiceOrNull> {
	const { model } = await nearestDefaults(project, ctx);
	if (await isOffered(model, project, ctx)) return model;
	const things = await ctx.get(Things, {});
	return (await nearestDefaults(await things.pi({}, ctx), ctx)).model;
}

/** Whether a new session there can use this model. */
export async function isOffered(model: ModelChoiceOrNull, project: WorkspaceId, ctx: ServerCtx): Promise<boolean> {
	if (model === null) return false;
	return listOffers(await ctx.get(SessionModels, { workspace: project, agents: "new" }), model, ctx);
}

/** The oldest one with this name right below `above`, not a nested one, which may be shared. */
async function findProject(name: string, above: WorkspaceId, ctx: ServerCtx): Promise<WorkspaceId | undefined> {
	const { rows } = await until((await ctx.get(Workspace, { workspace: above })).children, () => true, ctx);
	const wanted = keyOf(nameOf(name));
	const [found] = rows
		.filter((row) => row.kind === Project.name && keyOf(row.name) === wanted)
		.map(({ workspace }) => workspace)
		.sort(); // By age, because IDs start with the time
	return found;
}

/** The same, or a new one if there is none. */
async function projectCalled(
	name: string,
	above: WorkspaceId,
	input: { readonly folder: string; readonly machine?: MachineId },
	ctx: ServerCtx,
): Promise<WorkspaceId> {
	const found = await findProject(name, above, ctx);
	if (found !== undefined) return found;
	const things = await ctx.get(Things, {});
	const made = await makeWorkspace(things, Project, { workspace: above, name: nameOf(name), by: BY, input }, ctx);
	return made.workspace;
}

async function rename({ conversation, title }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await liveRow(conversation!, ctx);
	if (row === undefined) return NOT_FOUND;
	const place = withTicks(await ctx.get(Workspace, { workspace: row.session }), "rename");
	if (place === undefined) throw new Error("The server may not rename this session");
	await place.setName({ name: nameOf(title!) }, ctx);
	return DONE;
}

function nameOf(title: string): string {
	return title.trim().slice(0, NAME_MAX) || UNTITLED;
}

async function send({ conversation, text }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await liveRow(conversation!, ctx);
	if (row === undefined) return NOT_FOUND;
	await deliver(row, text!, ctx);
	return DONE;
}

/** Sends a message once, even if this stopped halfway the last time. */
async function deliver(row: Row, text: string, ctx: ServerCtx): Promise<void> {
	const digest = digestOf(text);
	const isUnfinished = !row.delivered && row.digest === digest;
	const pending = isUnfinished
		? row
		: await save({ ...row, digest, request: randomUUID(), sentAt: epochNow(), delivered: false }, ctx);
	const control = await ctx.get(SessionControl, { session: row.session });
	const author = { ...BY, name: "Agent tasks" };
	await control.send({ text, author, requestId: pending.request, whenBusy: "followUp" }, ctx);
	await save({ ...pending, delivered: true, started: true }, ctx);
}

async function hasMessage({ conversation, text, since }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await findRow(conversation!, ctx);
	return { ok: row?.delivered === true && row.digest === digestOf(text!) && row.sentAt >= Date.parse(since!) };
}

async function stop({ conversation }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await liveRow(conversation!, ctx);
	if (row === undefined) return NOT_FOUND;
	const control = await ctx.get(SessionControl, { session: row.session });
	await control.stop({}, ctx);
	// Each stopped helper tells the main agent, which may start it again
	for (let quiet = 0; quiet < QUIET_CHECKS; ) {
		const { main, all } = await runsOf(row.session, ctx);
		const busy = all.filter(isBusy);
		const helpers = busy.filter((one) => one !== main);
		for (const { conversation } of helpers) await control.stop({ conversation }, ctx);
		if (busy.length > 0) await control.stop({}, ctx);
		quiet = busy.length > 0 ? 0 : quiet + 1;
		await pause(QUIET_CHECK_MS, undefined, { signal: ctx.abortSignal });
	}
	return DONE;
}

async function notify({ conversation, ...notice }: Fields, ctx: ServerCtx): Promise<Answer> {
	const session = conversation ? await sessionFor(conversation, ctx) : undefined;
	await tellOwners(notice as Notice, session, ctx);
	return DONE;
}

/** What the agent said last in this turn, or nothing if it failed first. */
async function lastMessage({ conversation }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await liveRow(conversation!, ctx);
	if (row === undefined) return NOT_FOUND;
	const control = await ctx.get(SessionControl, { session: row.session });
	const { answers } = await control.answer({ entries: ENTRIES }, ctx);
	return { ok: answers.findLast(({ at }) => at >= row.sentAt)?.text ?? "" };
}

/** Why the latest turn failed: the words that came with it, or else Pi Roam's code. Empty if it didn't fail. */
async function failure({ conversation }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row = await liveRow(conversation!, ctx);
	if (row === undefined) return NOT_FOUND;
	const { main } = await runsOf(row.session, ctx);
	if (main?.run.kind !== "failed") return { ok: "" };
	const { reason, detail } = main.run;
	return { ok: WORDLESS.has(reason) ? reason : detail || reason };
}

function digestOf(text: string): string {
	return createHash("sha256").update(text).digest("hex");
}
