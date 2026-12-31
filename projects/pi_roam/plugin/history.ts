// Copies a conversation's history into another one. An entry is what Pi Roam stores for each message, answer and tool
// result, and together they are all that a model is sent. So a copy works with every provider.
import { type Context, epochNow, type SessionId } from "@earendil-works/pi-roam/v1";
import {
	type Conversation,
	type EntryDraft,
	type EntryId,
	type EntryRecord,
	LiveDoc,
	type Message,
} from "@earendil-works/pi-roam/v1/worker";
import { ForkNote } from "./contract.ts";

/** Which new entry stands for which of the original's. */
export type Pair = { readonly from: EntryId; readonly to: EntryId };
export type Page = { readonly entries: readonly EntryRecord[]; readonly isLast: boolean };

const PAGE = 50;
type Transaction = Parameters<Parameters<Conversation["commit"]>[0]>[0];
/** Pictures are stored in the entries, so a page of them could be tens of megabytes. */
const PAGE_CHARACTERS = 2_000_000;
const NOTE = `This session is a fork: a copy of another one up to here. You both go on from this point separately, in the same folder, and neither sees the other's new messages. Before you change files, make your own git worktree and work there. Helper agents, schedules and values that scripts stored stayed in the other session.`;

/** The finished answer given at `answeredAt`, or the newest if that is null. */
export async function findAnswer(from: Conversation, answeredAt: number | null, ctx: Context): Promise<EntryId | null> {
	for (let cursor: Parameters<Conversation["entries"]>[2]; ; ) {
		const page = await from.entries({ order: "descending" }, PAGE, cursor, ctx);
		const found = page.items.find((entry) => isAnswer(entry, answeredAt));
		if (found !== undefined) return found.id;
		if (page.next === undefined) return null;
		cursor = page.next;
	}
}

/** Whether the entry ended a turn with words. A copy up to there holds no half-finished tool call. */
function isAnswer(entry: EntryRecord, answeredAt: number | null): boolean {
	const message = entry.kind === "pi.assistant" ? entry.model?.[0] : undefined;
	if (message?.role !== "assistant" || message.stopReason !== "stop") return false;
	if (answeredAt !== null && message.timestamp !== answeredAt) return false;
	return message.content.some((part) => part.type === "text" && part.text.trim() !== "");
}

/** The entries after `after` up to `upTo`, oldest first, as many as fit in one page. */
export async function readPage(from: Conversation, after: EntryId | null, upTo: EntryId, ctx: Context): Promise<Page> {
	const start = after === null ? {} : { minEntryId: (after + 1) as EntryId };
	const { items, next } = await from.entries({ order: "ascending", maxEntryId: upTo, ...start }, PAGE, undefined, ctx);
	let size = 0;
	const over = items.findIndex((entry) => {
		size += JSON.stringify(entry).length;
		return size > PAGE_CHARACTERS;
	});
	const entries = over === -1 ? items : items.slice(0, Math.max(over, 1));
	return { entries, isLast: next === undefined && entries.length === items.length };
}

/** Adds the entries after those in `copied`, and says what each became. */
export async function writePage(
	to: Conversation,
	copied: readonly Pair[],
	entries: readonly EntryRecord[],
	ctx: Context,
): Promise<Pair[]> {
	return to.commit(async (tx) => {
		await refuseIfUsed(tx, to, copied.at(-1)?.to);
		const ids = new Map(copied.map((pair) => [pair.from, pair.to]));
		for (const entry of entries) ids.set(entry.id, (await tx.appendEntry(to.id, draftOf(entry, ids))).id);
		return entries.map(({ id }) => ({ from: id, to: ids.get(id)! }));
	}, ctx);
}

/** Tells the agent, and whoever reads the transcript, that this is a fork. */
export async function writeNote(to: Conversation, from: SessionId, last: EntryId, ctx: Context): Promise<void> {
	const message: Message = { role: "user", content: NOTE, timestamp: epochNow() };
	await to.commit(async (tx) => {
		await refuseIfUsed(tx, to, last);
		await tx.appendEntry(ForkNote, to.id, { model: [message], data: { from } });
	}, ctx);
}

/** Something put in between could split a tool call from its result. `last` is the newest entry copied so far. */
async function refuseIfUsed(tx: Transaction, to: Conversation, last: EntryId | undefined): Promise<void> {
	const isBusy = (await tx.doc(LiveDoc, to.id)).run !== undefined;
	if (isBusy || (await tx.latestEntryId(to.id)) !== last)
		throw new Error("The new session was used before its history was there");
}

/** The entry as a new one, naming the new entries where it named the original's. */
function draftOf({ id, kind, model, data, head, edits }: EntryRecord, ids: ReadonlyMap<EntryId, EntryId>): EntryDraft {
	const now = (named: EntryId): EntryId => {
		const found = ids.get(named);
		if (found === undefined) throw new Error(`Entry ${id} names entry ${named}, which wasn't copied`);
		return found;
	};
	return {
		kind,
		...(model && { model }),
		...(data !== undefined && { data }),
		...(head !== undefined && { head: head === id ? "self" : now(head) }),
		...(edits && { edits: edits.map((edit) => ({ ...edit, target: now(edit.target) })) }),
	};
}
