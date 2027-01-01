// What the pages hold. The task board's requests and answers are the task rules' own, in Python
// (projects/openhands/src/harness_helper/domain/task_board.py), which check every request. So none are described here.
import {
	admin,
	arr,
	bool,
	int,
	lit,
	method,
	nul,
	obj,
	oneOf,
	Server,
	Session,
	SessionId,
	type Static,
	str,
	union,
	unknown,
	viewer,
	WorkspaceId,
} from "@earendil-works/pi-roam/v1";
import { MachineId } from "@earendil-works/pi-roam/v1/environments";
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

/**
 * A message in the inbox of a task's owner, for a week. Marking it as done only clears it there: it tells no agent, and
 * approves nothing. `missed` are the owners in Notion that it couldn't reach.
 */
export const TaskNotice = tasksPlugin.request("notice", {
	version: 1,
	input: obj({ title: str(), task: str(), pull: str(), session: union([SessionId, nul()]), missed: str() }),
	answeredBy: { atLeast: viewer },
	describe: ({ title }) => title,
});

/** What a fork's transcript shows after the copied messages. */
export const ForkNote = tasksPlugin.entry<{ readonly from: SessionId }>("fork");

/** A sandbox and the sessions that use it. `address` is where its previews are. */
export const Sandbox = obj({
	name: str(),
	state: oneOf("free", "in_use", "cleaning", "unreachable"),
	address: str(),
	/** Only those that the reader may see. So a sandbox can be in use without any. */
	sessions: arr(obj({ id: WorkspaceId, name: str() })),
});
export type Sandbox = Static<typeof Sandbox>;

/**
 * The sandboxes among the SSH machines of its own project. An administrator can make one, and a friend is one in the
 * projects that they make. So `sandboxes.ts` uses only the owner's, and any other stays empty.
 */
const SandboxesKindV1 = tasksPlugin.thing("sandboxes", {
	version: 1,
	make: { atLeast: admin, for: "people" },
	input: obj({}),
	state: { sandboxes: arr(Sandbox) },
	ticks: { read: { label: messages.message("seeSandboxes"), for: "people", gives: ["sandboxes"], atLeast: viewer } },
});

/** Whether a session may use a machine. `free` are sandboxes that it could use instead. */
export const Claimed = union([
	obj({ granted: lit(true) }),
	obj({
		granted: lit(false),
		sandbox: str(),
		reason: oneOf("in_use", "cleaning"),
		free: arr(obj({ name: str(), machine: MachineId })),
	}),
]);
export type Claimed = Static<typeof Claimed>;

/** Its agents hold it too, which puts the gate in `worker.ts` on their tools. */
export const SandboxesKind = SandboxesKindV1.evolve(
	(edit) =>
		edit
			.addMethod("claim", obj({ machine: MachineId }), Claimed)
			.addTick("work", { label: messages.message("workInSandboxes"), gives: ["claim"] }),
	{ for: { work: "agents" }, atLeast: { work: viewer } },
);
export const SandboxesView = tasksPlugin.view("sandboxes");
