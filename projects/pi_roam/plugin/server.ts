import { contribute, defineFacet } from "@earendil-works/pi-roam/v1";
import { admitOwner, Http, ServerRuntime } from "@earendil-works/pi-roam/v1/server";
import { boardRunner } from "./commands.ts";
import { type Answer, TaskBoard } from "./contract.ts";
import { keepRunning } from "./pass.ts";
import { tasksPlugin } from "./plugin.ts";
import { answerQuestion, sessionFor } from "./sessions.ts";
import { isThisMachine, serveSignIn } from "./sign-in.ts";
import { serveStore } from "./store.ts";

const PASS_EVERY_MS = 30_000;
const COMMAND = ["notion-tasks", "pass"];
const BOARD_COMMAND = ["notion-tasks", "board"];
const BOARD_LIMIT_MS = 30_000;
const SETTINGS = "/etc/roam-notion/NOTION_TOKEN";
const OWNER_FILE = "/etc/roam-key/OWNER_EMAIL";

const log = (line: string) => console.log(`${new Date().toISOString()} Agent tasks: ${line}`);

export default defineFacet((host) => {
	serveStore(host);
	serveSignIn(host, { ownerFile: OWNER_FILE, isThisMachine });
	const ask = boardRunner(BOARD_COMMAND, { limitMs: BOARD_LIMIT_MS, log });
	host.serve(
		TaskBoard,
		() => ({
			list: (_args, ctx) => ask({ do: "list" }, ctx.abortSignal) as Promise<Answer<"list">>,
			read: (args, ctx) => ask({ do: "read", ...args }, ctx.abortSignal) as Promise<Answer<"task">>,
			save: (args, ctx) => ask({ do: "save", ...args }, ctx.abortSignal) as Promise<Answer<"task">>,
			move: (args, ctx) => ask({ do: "move", ...args }, ctx.abortSignal) as Promise<Answer<"moved">>,
			reply: (args, ctx) => ask({ do: "reply", ...args }, ctx.abortSignal) as Promise<Answer<"task">>,
		}),
		{ admit: admitOwner },
	);
	contribute(host, tasksPlugin.id("tasks"), (self) => {
		const runtime = self.registry(ServerRuntime);
		self.onLive(async (ctx) => {
			const options = {
				command: COMMAND,
				settings: SETTINGS,
				pauseMs: PASS_EVERY_MS,
				answer: (question: unknown) => answerQuestion(question, runtime.value.host, ctx),
				log,
			};
			await keepRunning(options, ctx.abortSignal ?? new AbortController().signal);
		});
		// The links on the Notion tasks. The session itself checks who may open it.
		self.contribute(Http, {
			routes: {
				[`GET ${tasksPlugin.route("session/:conversation")}`]: {
					page: true,
					handler: async ({ params }, ctx) => {
						const conversation = params.conversation ?? "";
						const session = await runtime.value.host.root((server) => sessionFor(conversation, server), ctx);
						if (session === undefined) return { kind: "error", status: 404 };
						return { kind: "redirect", to: `/at/w/${session}?app=pi.coding.app` };
					},
				},
			},
		});
		return {};
	});
});
