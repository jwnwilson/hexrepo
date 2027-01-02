// Puts a message about a task in its owners' inbox. What it says, and when, is up to the task rules in Python.
import { type PersonId, PI_WORKSPACE, type SessionId, until, type WorkspaceId } from "@earendil-works/pi-roam/v1";
import { People, RolePersons, raiseAsServer, Things } from "@earendil-works/pi-roam/v1/server";
import { TaskNotice } from "./contract.ts";
import { keyOf } from "./names.ts";
import { tasksPlugin } from "./plugin.ts";
import type { ServerCtx } from "./sessions.ts";

const BY = { kind: "plugin", plugin: tasksPlugin.name } as const;

export type Notice = {
	readonly title: string;
	readonly text: string;
	/** As in Notion, one on each line. Empty if the task has none. */
	readonly owners: string;
	readonly task: string;
	readonly pull: string;
};

/**
 * To everybody with an owner's name who can read the session. Otherwise to Pi Roam's owner, so that no message is lost.
 * `session` is missing if the task has none any more.
 */
export async function tellOwners(notice: Notice, session: SessionId | undefined, ctx: ServerCtx): Promise<void> {
	const things = await ctx.get(Things, {});
	const place = (session as string as WorkspaceId | undefined) ?? (await things.pi({}, ctx));
	const wanted = notice.owners.split("\n").filter(Boolean);
	const send = (person: PersonId, missed: string) => {
		const { title, task, pull } = notice;
		const input = { title, task, pull, session: session ?? null, missed };
		return raiseAsServer(
			things,
			TaskNotice,
			{ workspace: place, input, why: notice.text, to: [person], by: BY },
			ctx,
		);
	};
	const owner = await (await ctx.get(People, {})).owner({}, ctx);
	const people = await peopleCalled(wanted, ctx);
	const friends = people.filter(({ person }) => person !== owner.person);
	// Pi Roam refuses whoever can't read the session
	const sent = await Promise.allSettled(friends.map(({ person }) => send(person, "")));
	const reached = friends.filter((_, at) => sent[at]?.status === "fulfilled");
	const names = new Set([owner, ...reached].map(({ name }) => nameKey(name)));
	const missed = wanted.filter((name) => !names.has(nameKey(name)));
	const isOwners = wanted.some((name) => nameKey(name) === nameKey(owner.name));
	if (isOwners || missed.length > 0 || wanted.length === 0) await send(owner.person, missed.join(", "));
}

/** An accent can be a part of its letter or a character of its own, and looks the same. */
const nameKey = (name: string) => keyOf(name.normalize("NFC"));

async function peopleCalled(names: readonly string[], ctx: ServerCtx) {
	if (names.length === 0) return [];
	const keys = new Set(names.map(nameKey));
	const { persons } = await ctx.get(RolePersons, { workspace: PI_WORKSPACE });
	const ids = await until(persons, () => true, ctx);
	const people = await ctx.get(People, {});
	const known = await Promise.all(ids.map((person) => people.named({ person }, ctx)));
	return known.filter((one) => one !== null).filter(({ name }) => keys.has(nameKey(name)));
}
