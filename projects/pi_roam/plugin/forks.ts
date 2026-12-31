// Forks a session: makes a new one with the history up to an answer, so that both can go on separately.
import { setTimeout as pause } from "node:timers/promises";
import {
	awaitWithContext,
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
import { agentOf, isOffered, NAME_MAX, type ServerCtx } from "./sessions.ts";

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
	const original = await sessionReadBy(person, session, ctx);
	if (original === undefined) return NOT_FOUND;
	const history = await ctx.get(SessionHistory, { session });
	const upTo = await limited(history.findAnswer({ answeredAt }, ctx), ctx);
	if (upTo === null) return NOT_FOUND;
	const made = await makeFork(session, original, person, ctx);
	try {
		await limited(copy(session, made, upTo, ctx), ctx);
		return { session: made };
	} catch (error) {
		reportError("Agent tasks: could not copy a session's history", error, ctx);
		await archive(made, original.parent, ctx);
		return { error: "failed" };
	}
}

/** A session's worker may have to start first, or may never answer. */
function limited<T>(work: Promise<T>, ctx: ServerCtx): Promise<T> {
	return awaitWithContext(work, withAbortSignal(AbortSignal.timeout(LIMIT_MS), ctx));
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

/** A session like the original. With the project's own model if the original's is gone. */
async function makeFork(
	session: SessionId,
	{ name, parent, private: isPrivate }: Original,
	person: PersonId,
	ctx: ServerCtx,
): Promise<SessionId> {
	const agent = await agentOf(session, ctx);
	const main = await until(agent.main, (key) => key !== null, ctx);
	const { rows } = await until(agent.settings, () => true, ctx);
	const own = rows.find(({ conversation }) => conversation === main);
	const model = own?.model ?? (await until(agent.model, () => true, ctx));
	const location = own?.location ?? (await until(agent.location, () => true, ctx));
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
				...((await isOffered(model, parent, ctx)) && { model }),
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
		const page = await source.read({ after: copied.at(-1)?.from ?? null, upTo }, ctx);
		copied = [...copied, ...(await target.write({ copied: [...copied], entries: page.entries }, ctx))];
		isLast = page.isLast;
	}
	await target.writeNote({ from }, ctx);
}
