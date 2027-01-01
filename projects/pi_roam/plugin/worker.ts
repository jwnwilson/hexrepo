// Runs on every session's worker: reads and writes its history for the server, and limits its agents' tools.
import { allow, type Context, constant, contribute, defineFacet, deny, until } from "@earendil-works/pi-roam/v1";
import { conversationId } from "@earendil-works/pi-roam/v1/harness";
import type { Conversation, EntryRecord } from "@earendil-works/pi-roam/v1/worker";
import { HarnessPlugins, SessionHarness, SessionSettings } from "@earendil-works/pi-roam/v1/worker/harness";
import { AUTOMATION_GATE } from "./automation-gate.ts";
import { SessionHistory } from "./contract.ts";
import { findAnswer, readPage, writeNote, writePage } from "./history.ts";
import { tasksPlugin } from "./plugin.ts";

export default defineFacet((host) => {
	contribute(host, tasksPlugin.id("automation-gate"), (self) => {
		self.contribute(HarnessPlugins, [AUTOMATION_GATE]);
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
