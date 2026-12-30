// Answers the task rules' questions about sessions. It decides nothing about a task: the rules are in Python, in
// projects/openhands/src/notion_station.
import { createHash, randomUUID } from "node:crypto";
import { mkdir } from "node:fs/promises";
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
	withAbortSignal,
} from "@earendil-works/pi-roam/v1";
import { type MachineId, ThisDevice } from "@earendil-works/pi-roam/v1/environments";
import { makeWorkspace, OneThing, Things } from "@earendil-works/pi-roam/v1/server";
import { AgentKind, type RunState, SessionControl, SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import { tasksPlugin } from "./plugin.ts";
import { ConversationStore, type Row } from "./store.ts";

export type Answer = { readonly ok: string | boolean | null } | { readonly error: "not_found" | "failed" };

type ServerCtx = Ctx<PiRoamPrincipal>;
export type ServerHost = Pick<Host<PiRoamPrincipal>, "root">;
type Fields = Readonly<Record<string, string>>;
type Kind = { readonly needs: readonly string[]; answer(fields: Fields, ctx: ServerCtx): Promise<Answer> };

const DONE: Answer = { ok: null };
const NOT_FOUND: Answer = { error: "not_found" };
const FAILED: Answer = { error: "failed" };
/** A refused hold never sends a value, and a session's worker may have to start first. */
const ANSWER_LIMIT_MS = 60_000;
const NAME_MAX = 200;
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

const KINDS = new Map<unknown, Kind>([
	["status", { needs: [], answer: async ({ conversation }, ctx) => ({ ok: await status(conversation!, ctx) }) }],
	["start", { needs: ["folder", "text", "title"], answer: start }],
	["send", { needs: ["text"], answer: send }],
	["has_message", { needs: ["text", "since"], answer: hasMessage }],
	["stop", { needs: [], answer: stop }],
	["last_message", { needs: [], answer: lastMessage }],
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
	// Not from `SessionControl`, which would start the session's worker, and calls a failed turn idle
	const agents = await ctx.get(ThingsList, { workspace: row.session, kind: AgentKind.name, from: "" });
	const { rows } = await until(agents.list, (list) => list.rows.length > 0, ctx);
	const agent = await ctx.get(AgentKind.contract, { workspace: row.session, thing: idOf(AgentKind, rows[0]!)! });
	const main = await until(agent.main, (key) => key !== null, ctx);
	const conversations = await until(agent.conversations, () => true, ctx);
	const run = conversations.rows.find((one) => one.conversation === main)?.run;
	// Nothing reported yet: the worker is starting
	return run === undefined ? STATUSES.busy : STATUSES[run.kind];
}

async function start({ conversation, folder, text, title }: Fields, ctx: ServerCtx): Promise<Answer> {
	const row =
		(await liveRow(conversation!, ctx)) ??
		(await save(
			{
				conversation: conversation!,
				session: await makeSession(folder!, title!, ctx),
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

async function makeSession(folder: string, title: string, ctx: ServerCtx): Promise<SessionId> {
	await mkdir(folder, { recursive: true });
	const things = await ctx.get(Things, {});
	const device = await ctx.get(OneThing, { kind: ThisDevice.name });
	const machine = (await until(device.thing, (id) => id !== "", ctx)) as string as MachineId;
	const { workspace } = await makeWorkspace(
		things,
		SessionWorkspace,
		{
			workspace: await things.pi({}, ctx),
			name: title.trim().slice(0, NAME_MAX) || UNTITLED,
			by: BY,
			input: { location: { kind: "folder", location: { machine, folder } } },
		},
		ctx,
	);
	return sessionOf(workspace);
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
	await (await ctx.get(SessionControl, { session: row.session })).stop({}, ctx);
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

function digestOf(text: string): string {
	return createHash("sha256").update(text).digest("hex");
}
