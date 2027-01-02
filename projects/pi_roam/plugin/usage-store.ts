// Remembers the project and starter of each session that used tokens, because Pi Roam tells neither once the session is
// archived or deleted. Server code only: it checks no caller.
import {
	bool,
	type FacetHost,
	method,
	obj,
	type PiRoamPrincipal,
	queries,
	query,
	type Static,
	str,
} from "@earendil-works/pi-roam/v1";
import { tasksPlugin } from "./plugin.ts";

const COLUMNS = {
	session: str(),
	name: str(),
	/** Empty for a session outside any project. */
	project: str(),
	projectName: str(),
	/** Whether the task rules started it, for a task on the board. */
	isTask: bool(),
	/** Empty unless a person started it. */
	person: str(),
	personName: str(),
};
const Remembered = obj(COLUMNS);
export type Remembered = Static<typeof Remembered>;

export const UsageStore = tasksPlugin.local("usage-store", {
	version: 1,
	params: {},
	members: {
		sessions: queries(Remembered, { all: obj({}) }),
		save: method(Remembered),
		forget: method(obj({ session: str() })),
	},
});

const Sessions = tasksPlugin.table("usage-sessions", { version: 1, columns: COLUMNS, key: ["session"] });

export function serveUsageStore(host: FacetHost<PiRoamPrincipal>): void {
	host.serve(UsageStore, (_params, self) => {
		const sessions = self.table(Sessions);
		return {
			sessions: self.queries(
				sessions,
				{ map: (row) => row },
				{ all: (_none: Record<never, never>) => query(Sessions) },
			),
			save: (row, ctx) =>
				self.tx(async (tx) => {
					tx.put(sessions, row);
					return null;
				}, ctx),
			forget: ({ session }, ctx) =>
				self.tx(async (tx) => {
					tx.delete(sessions, { session });
					return null;
				}, ctx),
		};
	});
}
