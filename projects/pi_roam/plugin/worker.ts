// Runs on every session's worker: reads and writes its history for the server, and limits its agents: which tools they
// have, and that they stay out of a sandbox that another session uses.
import {
	allow,
	type Context,
	constant,
	contribute,
	defineFacet,
	deny,
	reportError,
	until,
	withTicks,
} from "@earendil-works/pi-roam/v1";
import { conversationId, conversationKey } from "@earendil-works/pi-roam/v1/harness";
import type { Conversation, EntryRecord } from "@earendil-works/pi-roam/v1/worker";
import { chord, defineExtension, hook, ToolTask } from "@earendil-works/pi-roam/v1/worker";
import {
	HarnessPlugins,
	SessionHarness,
	SessionSettings,
	thingHarness,
} from "@earendil-works/pi-roam/v1/worker/harness";
import { AUTOMATION_GATE } from "./automation-gate.ts";
import { SandboxesKind, SessionHistory } from "./contract.ts";
import { GOAL_GATE } from "./goal-gate.ts";
import { findAnswer, readPage, writeNote, writePage } from "./history.ts";
import { tasksPlugin } from "./plugin.ts";
import { REVIEW_SECTION } from "./review-section.ts";
import { lacksMachine, NOT_KNOWN, noMachine, refusal, usesMachine } from "./sandbox-gate.ts";

export default defineFacet((host) => {
	contribute(host, tasksPlugin.id("automation-gate"), (self) => {
		self.contribute(HarnessPlugins, [AUTOMATION_GATE]);
		return {};
	});
	contribute(host, tasksPlugin.id("review-section"), (self) => {
		self.contribute(HarnessPlugins, [
			defineExtension({ name: tasksPlugin.id("review-section"), sections: [REVIEW_SECTION] }),
		]);
		return {};
	});
	contribute(host, tasksPlugin.id("goal-gate"), (self) => {
		self.contribute(HarnessPlugins, [GOAL_GATE]);
		return {};
	});
	// Only for sessions in a project with the sandboxes, because only their agents hold the item
	contribute(host, tasksPlugin.id("sandbox-gate"), (self) => {
		const harness = self.registry(SessionHarness);
		thingHarness(self, SandboxesKind, (things) => {
			const [item] = things.flatMap(({ ref }) => withTicks(ref, "work") ?? []);
			if (item === undefined) return {};
			const beforeTool = hook(ToolTask, {
				beforeTool: async ({ name }, { conversationId: id }, context) => {
					if (!usesMachine(name)) return undefined;
					try {
						if (harness.value === undefined) throw new Error("The session isn't open");
						const location = await harness.value.location(conversationKey(id), context);
						if (location === undefined) return undefined;
						const { machine } = location;
						const answer = await chord((ctx) => item.claim({ machine }, ctx), context);
						return answer.granted ? undefined : { block: refusal(answer) };
					} catch (error) {
						context.abortSignal?.throwIfAborted();
						reportError("Agent tasks: could not ask for a sandbox", error, context);
						return { block: NOT_KNOWN };
					}
				},
			});
			// Afterwards, because some tools also work without a machine
			const afterTool = hook(ToolTask, {
				afterTool: async (_call, result, _api, context) => {
					if (!lacksMachine(result)) return undefined;
					try {
						const free = await chord((ctx) => item.listFree({}, ctx), context);
						return { isError: true, output: [{ type: "text", text: noMachine(free) }] };
					} catch (error) {
						context.abortSignal?.throwIfAborted();
						reportError("Agent tasks: could not ask for the free sandboxes", error, context);
						return undefined;
					}
				},
			});
			return { hooks: [beforeTool, afterTool] };
		});
		return {};
	});
	host.serve(
		SessionHistory,
		(_params, _principal, _admitted, self) => {
			const harness = self.registry(SessionHarness);
			const settings = self.registry(SessionSettings);
			const main = async (ctx: Context): Promise<Conversation> => {
				const open = await until(harness, (value) => value !== undefined, ctx);
				const known = await until(settings, (value) => value?.known === true, ctx);
				if (!known?.known || known.ended) throw new Error("This session has ended");
				const found = await open?.durable.conversation(conversationId(known.main), ctx);
				if (found === undefined) throw new Error("This session has no conversation");
				return found;
			};
			return {
				findAnswer: async ({ answeredAt }, ctx) => findAnswer(await main(ctx), answeredAt, ctx),
				read: async ({ after, upTo }, ctx) => readPage(await main(ctx), after, upTo, ctx),
				// Cast: what `read` gave, passed on by the server
				write: async ({ copied, entries }, ctx) =>
					writePage(await main(ctx), copied, entries as readonly EntryRecord[], ctx),
				writeNote: async ({ from, last }, ctx) => {
					await writeNote(await main(ctx), from, last, ctx);
					return null;
				},
			};
		},
		{ admit: (_params, { kind }) => constant(kind === "server" ? allow({}) : deny("Only for the server")) },
	);
});
