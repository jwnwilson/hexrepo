// The task board's page, and what it asks the server. The requests and answers are the task rules' own, in Python
// (projects/openhands/src/harness_helper/domain/task_board.py), which check every request. So none are described here.
import { admin, method, obj, Server, unknown } from "@earendil-works/pi-roam/v1";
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
