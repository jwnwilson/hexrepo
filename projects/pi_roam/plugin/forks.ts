// Forks a session: makes a new one with the history up to an answer, so that both can go on separately.
import { setTimeout as pause } from "node:timers/promises";
import {
	awaitWithContext,
	type Context,
	callerKeyOf,
	type PersonId,
	reportError,
	type SessionId,
	sessionOf,
	until,
	Workspace,
	type WorkspaceId,
	withAbortSignal,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { makeWorkspace, SessionAccess, Things } from "@earendil-works/pi-roam/v1/server";
import { SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import type { EntryId } from "@earendil-works/pi-roam/v1/worker";
import { type Forked, SessionHistory } from "./contract.ts";
import type { Pair } from "./history.ts";
import { agentOf, isOffered, modelIn, NAME_MAX, type ServerCtx } from "./sessions.ts";

export type { Forked } from "./contract.ts";
export type Copy = (from: SessionId, to: SessionId, upTo: EntryId, ctx: ServerCtx) => Promise<void>;
type Answer = { readonly session: SessionId; readonly answeredAt: number };
type Original = { readonly name: string; readonly parent: WorkspaceId; readonly private: boolean };

const LIMIT_MS = 60_000;
const ARCHIVE_TRIES = 20;
const ARCHIVE_PAUSE_MS = 500;
const ENDING = " (fork)";
const NOT_FOUND: Forked = { error: "not_found" };

/** Forks a session as this person, who must be able to read it. `ctx` is the server's. */
export async function forkSession(
	{ session, answeredAt }: Answer,
	person: PersonId,
	ctx: ServerCtx,
	copy: Copy = copyHistory,
): Promise<Forked> {
	const original = await limited(() => sessionReadBy(person, session, ctx), ctx);
	if (original === undefined) return NOT_FOUND;
	const history = await ctx.get(SessionHistory, { session });
	const upTo = await limited((step) => history.findAnswer({ answeredAt }, step), ctx);
	if (upTo === null) return NOT_FOUND;
	const made = await makeFork(session, original, person, ctx);
	try {
		await copy(session, made, upTo, ctx);
		return { session: made };
	} catch (error) {
		reportError("Agent tasks: could not copy a session's history", error, ctx);
		await archive(made, original.parent, ctx);
		return { error: "failed" };
	}
}

/** For one step, as a long history takes many. A session's worker may have to start first, or may never answer. */
function limited<T>(work: (step: Context) => Promise<T>, ctx: ServerCtx): Promise<T> {
	const step = withAbortSignal(AbortSignal.timeout(LIMIT_MS), ctx);
	return awaitWithContext(work(step), step);
}

async function archive(session: SessionId, parent: WorkspaceId, ctx: ServerCtx): Promise<void> {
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

async function sessionReadBy(person: PersonId, session: SessionId, ctx: ServerCtx): Promise<Original | undefined> {
	const access = await ctx.get(SessionAccess, { session, callerKey: callerKeyOf({ kind: "person", person }) });
	const answer = await until(access.answer, () => true, ctx);
	if (!answer?.ticks.includes("read")) return undefined;
	const info = await until((await ctx.get(Workspace, { workspace: session })).info, () => true, ctx);
	return info.present && info.parent !== null ? { ...info, parent: info.parent } : undefined;
}

/** The model and folder of the session's main agent. */
async function choicesOf(session: SessionId, ctx: ServerCtx) {
	const agent = await agentOf(session, ctx);
	const main = await until(agent.main, (key) => key !== null, ctx);
	const { rows } = await until(agent.settings, () => true, ctx);
	const own = rows.find(({ conversation }) => conversation === main);
	return {
		model: own?.model ?? (await until(agent.model, () => true, ctx)),
		location: own?.location ?? (await until(agent.location, () => true, ctx)),
	};
}

/** A session like the original. With the project's own model if the original's is gone. */
async function makeFork(
	session: SessionId,
	{ name, parent, private: isPrivate }: Original,
	person: PersonId,
	ctx: ServerCtx,
): Promise<SessionId> {
	const { model, location } = await limited(() => choicesOf(session, ctx), ctx);
	const { workspace } = await makeWorkspace(
		await ctx.get(Things, {}),
		SessionWorkspace,
		{
			workspace: parent,
			name: name.slice(0, NAME_MAX - ENDING.length) + ENDING,
			by: { kind: "person", person },
			input: {
				shared: !isPrivate,
				location: location && { kind: "folder", location },
				model: (await isOffered(model, parent, ctx)) ? model : await modelIn(parent, ctx),
			},
		},
		ctx,
	);
	return sessionOf(workspace);
}

async function copyHistory(from: SessionId, to: SessionId, upTo: EntryId, ctx: ServerCtx): Promise<void> {
	const source = await ctx.get(SessionHistory, { session: from });
	const target = await ctx.get(SessionHistory, { session: to });
	let copied: readonly Pair[] = [];
	for (let isLast = false; !isLast; ) {
		const page = await limited((step) => source.read({ after: copied.at(-1)?.from ?? null, upTo }, step), ctx);
		const entries = { copied: [...copied], entries: page.entries };
		copied = [...copied, ...(await limited((step) => target.write(entries, step), ctx))];
		isLast = page.isLast;
	}
	const last = copied.at(-1)!.to; // At least the answer
	await limited((step) => target.writeNote({ from, last }, step), ctx);
}
