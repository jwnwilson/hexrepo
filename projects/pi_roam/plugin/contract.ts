// The task board's page, and what it asks the server. The requests and answers are the task rules' own, in Python
// (projects/openhands/src/harness_helper/domain/task_board.py), which check every request. So none are described here.
import {
	admin,
	arr,
	bool,
	int,
	method,
	nul,
	obj,
	oneOf,
	Server,
	Session,
	SessionId,
	type Static,
	union,
	unknown,
} from "@earendil-works/pi-roam/v1";
import type { EntryId } from "@earendil-works/pi-roam/v1/worker";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";

/** The board in the coding app's sidebar. Pi Roam makes the only one, which nobody can move or remove. It holds nothing. */
export const BoardKind = tasksPlugin.thing("board", {
	version: 1,
	seed: { name: "Agent tasks", input: {} },
	state: {},
	ticks: { read: { label: messages.message("open"), for: "people", gives: [], atLeast: admin } },
});
export const BoardView = tasksPlugin.view("board");

/** Why there is no answer. Data, not a thrown error, whose words Pi Roam would show on the page whatever they are. */
export type Problem = { readonly error: string; readonly message: string };

/** Only Pi Roam's owner may hold it (`server.ts`). */
export const TaskBoard = tasksPlugin.remote("task-board", {
	version: 2,
	params: {},
	hostAddress: () => Server(),
	admission: obj({}),
	state: {},
	methods: { ask: method(obj({ request: unknown() }), unknown()) },
});

const Id = int<EntryId>({ min: 1 });
const Pairs = arr(obj({ from: Id, to: Id }));

/** A session's history, on its own worker. Only for the server, which copies one session's into another. */
export const SessionHistory = tasksPlugin.remote("session-history", {
	version: 1,
	params: { session: SessionId },
	hostAddress: ({ session }) => Session({ session }),
	admission: obj({}),
	methods: {
		findAnswer: method(obj({ answeredAt: int({ min: 0 }) }), union([Id, nul()])),
		read: method(obj({ after: union([Id, nul()]), upTo: Id }), obj({ entries: unknown(), isLast: bool() })),
		write: method(obj({ copied: Pairs, entries: unknown() }), Pairs),
		writeNote: method(obj({ from: SessionId, last: Id }), nul()),
	},
});

const Forked = union([
	obj({ session: SessionId }),
	obj({ error: oneOf("not_found", "not_allowed", "busy", "failed") }),
]);
export type Forked = Static<typeof Forked>;

/** Forks a session from an answer, for a person who can read it and may start sessions in its project (`forks.ts`). */
export const SessionForks = tasksPlugin.remote("session-forks", {
	version: 1,
	params: {},
	hostAddress: () => Server(),
	admission: obj({}),
	state: {},
	methods: { fork: method(obj({ session: SessionId, answeredAt: int({ min: 0 }) }), Forked) },
});

/** What a fork's transcript shows after the copied messages. */
export const ForkNote = tasksPlugin.entry<{ readonly from: SessionId }>("fork");
