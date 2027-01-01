// What the plugin remembers. Server code only: it checks no caller.
// - Which session belongs to which conversation of the task rules, and the latest message sent to it. The rules choose a
//   conversation's ID before it starts, and Pi Roam chooses its session's.
// - Which sandboxes a job used, which session may use each, and who made each Sandboxes item.
import {
	bool,
	EpochMs,
	eq,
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
		rows: queries(Row, { one: obj({ conversation: str() }) }),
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
const MAKER_COLUMNS = { thing: ThingId, person: PersonId };

const SandboxRow = obj({ ...SANDBOX_COLUMNS, quietSince: union([int(), nul()]) });
export type SandboxRow = Static<typeof SandboxRow>;
const ClaimRow = obj(CLAIM_COLUMNS);
const ClaimAnswer = oneOf("granted", "in_use", "cleaning");
const MakerRow = obj(MAKER_COLUMNS);

export const SandboxStore = tasksPlugin.local("sandbox-store", {
	version: 1,
	params: {},
	members: {
		sandboxes: queries(SandboxRow, { one: obj({ name: str() }) }),
		save: method(SandboxRow),
		claims: queries(ClaimRow, { one: obj({ name: str() }) }),
		/** Gives a sandbox to this session, unless another has it or it is being cleaned. */
		claim: method(ClaimRow, ClaimAnswer),
		unclaim: method(obj({ name: str() })),
		makers: queries(MakerRow, { one: obj({ thing: ThingId }) }),
		/** Remembers who made an item. Pi Roam doesn't tell afterwards. */
		madeBy: method(MakerRow),
		forget: method(obj({ thing: ThingId })),
	},
});

const SandboxRows = tasksPlugin.table("sandboxes", { version: 1, columns: SANDBOX_COLUMNS, key: ["name"] });
const ClaimRows = tasksPlugin.table("sandbox-claims", { version: 1, columns: CLAIM_COLUMNS, key: ["name"] });
const MakerRows = tasksPlugin.table("sandbox-item-makers", { version: 1, columns: MAKER_COLUMNS, key: ["thing"] });

export function serveStore(host: FacetHost<PiRoamPrincipal>): void {
	serveConversations(host);
	serveSandboxStore(host);
}

function serveSandboxStore(host: FacetHost<PiRoamPrincipal>): void {
	host.serve(SandboxStore, (_params, self) => {
		const sandboxes = self.table(SandboxRows);
		const claims = self.table(ClaimRows);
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
					if ((await tx.get(sandboxes, { name }))?.isCleaning === true) return "cleaning";
					const held = await tx.get(claims, { name });
					if (held === undefined) tx.put(claims, { name, session });
					return held === undefined || held.session === session ? "granted" : "in_use";
				}, ctx),
			unclaim: ({ name }, ctx) =>
				self.tx(async (tx) => {
					tx.delete(claims, { name });
					return null;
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
