// Whether a session's agents run, and how to stop them.
import { setTimeout as pause } from "node:timers/promises";
import { type Ctx, idOf, type PiRoamPrincipal, type SessionId, ThingsList, until } from "@earendil-works/pi-roam/v1";
import { AgentKind, type ConversationInfo, SessionControl } from "@earendil-works/pi-roam/v1/sessions";

type ServerCtx = Ctx<PiRoamPrincipal>;

/** A session has stopped once nothing ran for this many checks in a row. */
const QUIET_CHECKS = 3;
const QUIET_CHECK_MS = 300;

export const isBusy = ({ run }: ConversationInfo) => run.kind === "busy";

/** What Pi Roam keeps about a session's agents, without starting its worker. */
export async function agentOf(session: SessionId, ctx: ServerCtx) {
	const agents = await ctx.get(ThingsList, { workspace: session, kind: AgentKind.name, from: "" });
	const { rows } = await until(agents.list, (list) => list.rows.length > 0, ctx);
	return ctx.get(AgentKind.contract, { workspace: session, thing: idOf(AgentKind, rows[0]!)! });
}

/** The main agent and its helpers, as the session's worker last reported them. */
export async function runsOf(session: SessionId, ctx: ServerCtx) {
	// Not from `SessionControl`, which would start the session's worker, and calls a failed turn idle
	const agent = await agentOf(session, ctx);
	const main = await until(agent.main, (key) => key !== null, ctx);
	const { rows: all } = await until(agent.conversations, () => true, ctx);
	return { main: all.find(({ conversation }) => conversation === main), all };
}

/** Stops every agent of this session. It throws if it can't tell that they stopped before `ctx` ends. */
export async function stopSession(session: SessionId, ctx: ServerCtx): Promise<void> {
	const control = await ctx.get(SessionControl, { session });
	await control.stop({}, ctx);
	// Each stopped helper tells the main agent, which may start it again
	for (let quiet = 0; quiet < QUIET_CHECKS; ) {
		const { main, all } = await runsOf(session, ctx);
		const busy = all.filter(isBusy);
		const helpers = busy.filter((one) => one !== main);
		for (const { conversation } of helpers) await control.stop({ conversation }, ctx);
		if (busy.length > 0) await control.stop({}, ctx);
		quiet = busy.length > 0 ? 0 : quiet + 1;
		await pause(QUIET_CHECK_MS, undefined, { signal: ctx.abortSignal });
	}
}
