// What the plugin remembers. Server code only: it checks no caller.
// - Which session belongs to which conversation of the task rules, and the latest message sent to it. The rules choose a
//   conversation's ID before it starts, and Pi Roam chooses its session's.
// - Which sandboxes a job used, which session may use each, which sessions the owner took one from, and who made each
//   Sandboxes item.
import {
	and,
	arr,
	bool,
	EpochMs,
	epochNow,
	eq,
	evolveTable,
	type FacetHost,
	int,
	method,
	nul,
	obj,
	oneOf,
	PersonId,
	type PiRoamPrincipal,
	queries,
	query,
	SessionId,
	type Static,
	str,
	ThingId,
	union,
	WorkspaceId,
} from "@earendil-works/pi-roam/v1";
import { held, TAKEN } from "./occupancy.ts";
import { tasksPlugin } from "./plugin.ts";

const COLUMNS = {
	conversation: str(),
	session: SessionId,
	/** The latest message's `requestId`: Pi Roam takes a message with the same one only once. */
	request: str(),
	/** A hash of the latest message, so its text isn't kept twice. */
	digest: str(),
	sentAt: EpochMs,
	/** Whether the latest message arrived. */
	delivered: bool(),
	/** Whether any message ever arrived. */
	started: bool(),
};

const Row = obj(COLUMNS);
export type Row = Static<typeof Row>;

export const ConversationStore = tasksPlugin.local("store", {
	version: 1,
	params: {},
	members: {
		rows: queries(Row, { one: obj({ conversation: str() }), ofSession: obj({ session: SessionId }) }),
		save: method(Row),
	},
});

const Rows = tasksPlugin.table("conversations", { version: 1, columns: COLUMNS, key: ["conversation"] });

const SANDBOX_COLUMNS = {
	/** Not the machine's ID, so that a machine added again is still known to be dirty. */
	name: str(),
	isDirty: bool(),
	/** 0 for none, because a column can't be empty. */
	quietSince: int(),
	isCleaning: bool(),
	/** The name of the last session, which can't be read once it is archived. */
	job: str(),
};
const CLAIM_COLUMNS = { name: str(), session: WorkspaceId };
/** A session that the owner took this sandbox from. It only gets it back if its agent asks for it again. */
const RELEASE_COLUMNS = {
	name: str(),
	session: WorkspaceId,
	/** Whether its agent heard of it. */
	isTold: bool(),
};
/** A session that was refused a sandbox while no other was free, and since when. */
const WAIT_COLUMNS = { session: WorkspaceId, since: int() };
const MAKER_COLUMNS = { thing: ThingId, person: PersonId };

const SandboxRow = obj({ ...SANDBOX_COLUMNS, quietSince: union([int(), nul()]) });
export type SandboxRow = Static<typeof SandboxRow>;
const Claim = obj(CLAIM_COLUMNS);
/** `since` is when the session got the sandbox, or 0 if that was before this was kept. */
const ClaimRow = obj({ ...CLAIM_COLUMNS, since: int() });
export type ClaimRow = Static<typeof ClaimRow>;
const ClaimAnswer = oneOf("granted", "in_use", "cleaning", "taken");
export const Released = oneOf("released", "not_held");
export type Released = Static<typeof Released>;
const MakerRow = obj(MAKER_COLUMNS);

export const SandboxStore = tasksPlugin.local("sandbox-store", {
	version: 1,
	params: {},
	members: {
		sandboxes: queries(SandboxRow, { one: obj({ name: str() }) }),
		save: method(SandboxRow),
		claims: queries(ClaimRow, { one: obj({ name: str() }) }),
		/**
		 * Gives a sandbox to this session, unless another has it or it is being cleaned. A session that the owner took it
		 * from hears that first.
		 */
		claim: method(Claim, ClaimAnswer),
		/** Takes a sandbox from this session, if it has it. Nobody gets it until it is cleaned. */
		takeBack: method(Claim, Released),
		releases: queries(obj(RELEASE_COLUMNS), { one: Claim }),
		unclaim: method(obj({ name: str() })),
		/** Remembers that this session waits for a sandbox. It no longer does once it gets one. */
		wait: method(obj({ session: WorkspaceId })),
		endWait: method(obj({ session: WorkspaceId })),
		waits: queries(obj(WAIT_COLUMNS), { all: obj({}) }),
		/**
		 * Keeps these sandboxes from everybody until they restarted, and answers whether it did. All or none: not if one
		 * has a session or its files. One that is already kept for a restart has neither, even if it never comes back.
		 */
		hold: method(obj({ names: arr(str()), now: int() }), bool()),
		makers: queries(MakerRow, { one: obj({ thing: ThingId }) }),
		/** Remembers who made an item. Pi Roam doesn't tell afterwards. */
		madeBy: method(MakerRow),
		forget: method(obj({ thing: ThingId })),
	},
});

const SandboxRows = tasksPlugin.table("sandboxes", { version: 1, columns: SANDBOX_COLUMNS, key: ["name"] });
const ClaimRowsV1 = tasksPlugin.table("sandbox-claims", { version: 1, columns: CLAIM_COLUMNS, key: ["name"] });
const ClaimRows = evolveTable(ClaimRowsV1, (table) => table.add("since", int({ default: 0 })));
const ReleaseRows = tasksPlugin.table("sandbox-releases", {
	version: 1,
	columns: RELEASE_COLUMNS,
	key: ["name", "session"],
});
const WaitRows = tasksPlugin.table("sandbox-waits", { version: 1, columns: WAIT_COLUMNS, key: ["session"] });
const MakerRows = tasksPlugin.table("sandbox-item-makers", { version: 1, columns: MAKER_COLUMNS, key: ["thing"] });

export function serveStore(host: FacetHost<PiRoamPrincipal>): void {
	serveConversations(host);
	serveSandboxStore(host);
}

function serveSandboxStore(host: FacetHost<PiRoamPrincipal>): void {
	host.serve(SandboxStore, (_params, self) => {
		const sandboxes = self.table(SandboxRows);
		const claims = self.table(ClaimRows);
		const releases = self.table(ReleaseRows);
		const waits = self.table(WaitRows);
		const makers = self.table(MakerRows);
		return {
			sandboxes: self.queries(
				sandboxes,
				{ map: (row) => ({ ...row, quietSince: row.quietSince || null }) },
				{ one: ({ name }: { name: string }) => query(SandboxRows).where((row) => eq(row.name, name)) },
			),
			save: (row, ctx) =>
				self.tx(async (tx) => {
					tx.put(sandboxes, { ...row, quietSince: row.quietSince ?? 0 });
					return null;
				}, ctx),
			claims: self.queries(
				claims,
				{ map: (row) => row },
				{ one: ({ name }: { name: string }) => query(ClaimRows).where((row) => eq(row.name, name)) },
			),
			claim: ({ name, session }, ctx) =>
				self.tx(async (tx) => {
					if ((await tx.get(releases, { name, session }))?.isTold === false) {
						tx.put(releases, { name, session, isTold: true });
						return "taken";
					}
					if ((await tx.get(sandboxes, { name }))?.isCleaning === true) return "cleaning";
					const held = await tx.get(claims, { name });
					if (held !== undefined && held.session !== session) return "in_use";
					if (held === undefined) tx.put(claims, { name, session, since: epochNow() });
					tx.delete(releases, { name, session });
					tx.delete(waits, { session });
					return "granted";
				}, ctx),
			takeBack: ({ name, session }, ctx) =>
				self.tx(async (tx) => {
					const found = await tx.get(sandboxes, { name });
					const held = await tx.get(claims, { name });
					if (held?.session !== session || found?.isCleaning === true) return "not_held";
					tx.delete(claims, { name });
					tx.put(releases, { name, session, isTold: false });
					tx.put(sandboxes, { name, job: found?.job ?? "", ...TAKEN, quietSince: 0 });
					return "released";
				}, ctx),
			releases: self.queries(
				releases,
				{ map: (row) => row },
				{
					one: ({ name, session }: Static<typeof Claim>) =>
						query(ReleaseRows).where((row) => and(eq(row.name, name), eq(row.session, session))),
				},
			),
			unclaim: ({ name }, ctx) =>
				self.tx(async (tx) => {
					tx.delete(claims, { name });
					return null;
				}, ctx),
			wait: ({ session }, ctx) =>
				self.tx(async (tx) => {
					if ((await tx.get(waits, { session })) === undefined) tx.put(waits, { session, since: epochNow() });
					return null;
				}, ctx),
			endWait: ({ session }, ctx) =>
				self.tx(async (tx) => {
					tx.delete(waits, { session });
					return null;
				}, ctx),
			waits: self.queries(waits, { map: (row) => row }, { all: (_none: Record<never, never>) => query(WaitRows) }),
			hold: ({ names, now }, ctx) =>
				self.tx(async (tx) => {
					const found = await Promise.all(
						names.map(async (name) => ({
							name,
							row: await tx.get(sandboxes, { name }),
							claim: await tx.get(claims, { name }),
						})),
					);
					if (found.some(({ row, claim }) => claim !== undefined || row?.isDirty)) return false;
					for (const { name, row } of found) {
						tx.put(sandboxes, { name, job: row?.job ?? "", ...held(now), quietSince: now });
					}
					return true;
				}, ctx),
			makers: self.queries(
				makers,
				{ map: (row) => row },
				{ one: ({ thing }: { thing: ThingId }) => query(MakerRows).where((row) => eq(row.thing, thing)) },
			),
			madeBy: (row, ctx) =>
				self.tx(async (tx) => {
					tx.put(makers, row);
					return null;
				}, ctx),
			forget: ({ thing }, ctx) =>
				self.tx(async (tx) => {
					tx.delete(makers, { thing });
					return null;
				}, ctx),
		};
	});
}

function serveConversations(host: FacetHost<PiRoamPrincipal>): void {
	host.serve(ConversationStore, (_params, self) => {
		const rows = self.table(Rows);
		return {
			rows: self.queries(
				rows,
				{ map: (row) => row },
				{
					one: ({ conversation }: { conversation: string }) =>
						query(Rows).where((row) => eq(row.conversation, conversation)),
					ofSession: ({ session }: { session: SessionId }) => query(Rows).where((row) => eq(row.session, session)),
				},
			),
			save: (row, ctx) =>
				self.tx(async (tx) => {
					tx.put(rows, row);
					return null;
				}, ctx),
		};
	});
}
