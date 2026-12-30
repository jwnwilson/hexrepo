import { contribute, defineFacet } from "@earendil-works/pi-roam/v1";
import { Http, ServerRuntime } from "@earendil-works/pi-roam/v1/server";
import { keepRunning } from "./pass.ts";
import { tasksPlugin } from "./plugin.ts";
import { answerQuestion, sessionFor } from "./sessions.ts";
import { serveStore } from "./store.ts";

const PASS_EVERY_MS = 30_000;
const COMMAND = ["notion-tasks", "pass"];
const SETTINGS = "/etc/roam-notion/NOTION_TOKEN";

export default defineFacet((host) => {
	serveStore(host);
	contribute(host, tasksPlugin.id("tasks"), (self) => {
		const runtime = self.registry(ServerRuntime);
		self.onLive(async (ctx) => {
			const options = {
				command: COMMAND,
				settings: SETTINGS,
				pauseMs: PASS_EVERY_MS,
				answer: (question: unknown) => answerQuestion(question, runtime.value.host, ctx),
				log: (line: string) => console.log(`${new Date().toISOString()} Agent tasks: ${line}`),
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
