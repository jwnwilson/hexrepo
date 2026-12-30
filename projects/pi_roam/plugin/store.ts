// Which session belongs to which conversation of the task rules, and the latest message sent to it. The rules choose a
// conversation's ID before it starts, and Pi Roam chooses its session's. Server code only: it checks no caller.
import {
	bool,
	EpochMs,
	eq,
	type FacetHost,
	method,
	obj,
	type PiRoamPrincipal,
	queries,
	query,
	SessionId,
	type Static,
	str,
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

export function serveStore(host: FacetHost<PiRoamPrincipal>): void {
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
