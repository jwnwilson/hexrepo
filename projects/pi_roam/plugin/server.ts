import { awaitWithContext, BACKGROUND_CONTEXT, contribute, defineFacet, reportError } from "@earendil-works/pi-roam/v1";
import { admitOwner, Http, ServerRuntime, thingServer } from "@earendil-works/pi-roam/v1/server";
import { boardRunner } from "./commands.ts";
import { BoardKind, SessionForks, TaskBoard } from "./contract.ts";
import { forkSession } from "./forks.ts";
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
	thingServer(host, BoardKind, { implement: () => ({}) });
	const ask = boardRunner(BOARD_COMMAND, { limitMs: BOARD_LIMIT_MS, log });
	host.serve(TaskBoard, () => ({ ask: ({ request }, ctx) => ask(request, ctx.abortSignal) }), { admit: admitOwner });
	host.serve(
		SessionForks,
		(_params, principal, _admitted, self) => {
			const runtime = self.registry(ServerRuntime);
			return {
				fork: (answer, ctx) => {
					// Never happens: only the owner is let in
					if (principal.kind !== "person") throw new Error("Only a person may fork a session");
					const { host } = runtime.value;
					// Goes on if the page is closed, so that no half-made session is left
					const forking = host.root(async (server) => {
						try {
							return await forkSession(answer, principal.person, server);
						} catch (error) {
							reportError("Agent tasks: could not fork a session", error, server);
							throw error;
						}
					}, BACKGROUND_CONTEXT);
					return awaitWithContext(forking, ctx);
				},
			};
		},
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
		// The links on the Notion tasks. Public, because a browser that follows a link doesn't say who is signed in: only
		// Pi Roam's own page does. It gives away nothing but the session's address, and that page checks who may open it.
		self.contribute(Http, {
			routes: {
				[`GET ${tasksPlugin.route("session/:conversation")}`]: {
					public: true,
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
