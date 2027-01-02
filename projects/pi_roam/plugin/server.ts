import {
	allow,
	awaitWithContext,
	BACKGROUND_CONTEXT,
	constant,
	contribute,
	defineFacet,
	deny,
	type PersonId,
	reportError,
} from "@earendil-works/pi-roam/v1";
import {
	admitOwner,
	Http,
	ServerRuntime,
	serveRequestTypes,
	serveSelections,
	thingServer,
} from "@earendil-works/pi-roam/v1/server";
import { boardRunner } from "./commands.ts";
import {
	BoardKind,
	GuideKind,
	RecentSessions,
	SessionForks,
	SkillsKind,
	SkillTree,
	TaskBoard,
	TaskNotice,
} from "./contract.ts";
import { forkSession } from "./forks.ts";
import { keepRunning } from "./pass.ts";
import { tasksPlugin } from "./plugin.ts";
import { keepLooking, Sandboxes, serveSandboxes } from "./sandboxes.ts";
import { answerQuestion, type ServerCtx, sessionFor } from "./sessions.ts";
import { isThisMachine, serveSignIn } from "./sign-in.ts";
import { skillTreeMethods } from "./skills-tree-server.ts";
import { serveStore } from "./store.ts";
import { serveUsage } from "./usage-server.ts";

const PASS_EVERY_MS = 30_000;
const LOOK_EVERY_MS = 30_000;
const COMMAND = ["notion-tasks", "pass"];
const BOARD_COMMAND = ["notion-tasks", "board"];
const BOARD_LIMIT_MS = 30_000;
const SETTINGS = "/etc/roam-notion/NOTION_TOKEN";
const OWNER_FILE = "/etc/roam-key/OWNER_EMAIL";

const logAs = (who: string) => (line: string) => console.log(`${new Date().toISOString()} ${who}: ${line}`);
const log = logAs("Agent tasks");
const logSandboxes = logAs("Sandboxes");

export default defineFacet((host) => {
	serveStore(host);
	serveSignIn(host, { ownerFile: OWNER_FILE, isThisMachine });
	thingServer(host, BoardKind, { implement: () => ({}) });
	serveUsage(host);
	thingServer(host, GuideKind, { implement: () => ({}) });
	thingServer(host, SkillsKind, { implement: () => ({}) });
	// Only Pi Roam's owner reads and saves skill files on this machine
	host.serve(SkillTree, () => skillTreeMethods, { admit: admitOwner });
	serveSelections(host, [RecentSessions]);
	serveSandboxes(host, logSandboxes);
	contribute(host, tasksPlugin.id("sandboxes-timer"), (self) => {
		const sandboxes = self.get(Sandboxes, {});
		self.onLive((ctx) => keepLooking(sandboxes, LOOK_EVERY_MS, ctx, ctx.abortSignal ?? new AbortController().signal));
		return {};
	});
	const ask = boardRunner(BOARD_COMMAND, { limitMs: BOARD_LIMIT_MS, log });
	host.serve(TaskBoard, () => ({ ask: ({ request }, ctx) => ask(request, ctx.abortSignal) }), { admit: admitOwner });
	/** Who has a fork running. Each copies a whole history, so one person can't keep the server busy with them. */
	const forking = new Set<PersonId>();
	host.serve(
		SessionForks,
		(_params, principal, _admitted, self) => {
			const runtime = self.registry(ServerRuntime);
			return {
				fork: async (answer, ctx) => {
					// Never happens: only people are let in
					if (principal.kind !== "person") throw new Error("Only a person may fork a session");
					const { person } = principal;
					if (forking.has(person)) return { error: "busy" };
					forking.add(person);
					const { host } = runtime.value;
					const forkFor = (asker: ServerCtx) =>
						host.root(async (server) => {
							try {
								return await forkSession(answer, asker, server);
							} catch (error) {
								reportError("Agent tasks: could not fork a session", error, server);
								throw error;
							}
						}, BACKGROUND_CONTEXT);
					// Goes on if the page is closed, so that no half-made session is left
					const forked = host
						.root(forkFor, BACKGROUND_CONTEXT, { principal })
						.finally(() => forking.delete(person));
					return awaitWithContext(forked, ctx);
				},
			};
		},
		// What each person may fork is decided for each session
		{ admit: (_params, { kind }) => constant(kind === "person" ? allow({}) : deny("Only for people")) },
	);
	contribute(host, tasksPlugin.id("tasks"), (self) => {
		serveRequestTypes(self, [TaskNotice]);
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
