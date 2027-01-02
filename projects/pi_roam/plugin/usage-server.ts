// Serves the Usage page's breakdown, and keeps what it needs up to date.
import { setTimeout as pause } from "node:timers/promises";
import { contribute, type FacetHost, type PiRoamPrincipal, reportError } from "@earendil-works/pi-roam/v1";
import { ServerRuntime, thingServer } from "@earendil-works/pi-roam/v1/server";
import { UsageKind } from "./contract.ts";
import { tasksPlugin } from "./plugin.ts";
import { breakdownFor, rememberSessions } from "./usage-breakdown.ts";
import { serveUsageStore } from "./usage-store.ts";

const REMEMBER_EVERY_MS = 60_000;

export function serveUsage(host: FacetHost<PiRoamPrincipal>): void {
	serveUsageStore(host);
	thingServer(host, UsageKind, {
		implement: ({ caller, self }) => {
			const runtime = self.registry(ServerRuntime);
			return {
				breakdown: async ({ days }, ctx) => {
					// Never happens: only people get it
					if (caller.kind !== "person") throw new Error("Only a person may read the usage");
					return { found: await breakdownFor(caller.person, days, runtime.value, ctx) };
				},
			};
		},
	});
	contribute(host, tasksPlugin.id("usage-timer"), (self) => {
		const runtime = self.registry(ServerRuntime);
		self.onLive(async (ctx) => {
			const signal = ctx.abortSignal ?? new AbortController().signal;
			while (!signal.aborted) {
				const { host, dataDir } = runtime.value;
				await rememberSessions(host, dataDir, ctx).catch((error: unknown) => {
					if (!signal.aborted) reportError("Usage: could not note the sessions' projects", error, ctx);
				});
				await pause(REMEMBER_EVERY_MS, undefined, { signal }).catch(() => {});
			}
		});
		return {};
	});
}
