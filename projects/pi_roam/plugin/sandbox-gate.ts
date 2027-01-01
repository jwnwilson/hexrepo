// What an agent hears when it may not use a sandbox, and for which tools that is asked. Only rules: `worker.ts` asks.
import type { Claimed } from "./contract.ts";

/**
 * Tools that only reach Pi Roam, so that an agent can still move to another sandbox. A script's own calls are asked
 * about one by one. Any other tool may use the machine, also one that Pi Roam adds later.
 */
const ELSEWHERE = /^(codemode$|pi__(sessions|things|subagents)__)/;
const MOVE = "pi__sessions__session__configure";

export function usesMachine(tool: string): boolean {
	return !ELSEWHERE.test(tool);
}

export const NOT_KNOWN =
	"Nobody can tell right now whether another session uses this sandbox, so nothing was run. Try again in a minute. " +
	"If it stays like this, stop and tell the people here.";

/** Why this agent can't use the sandbox, and what to do instead. */
export function refusal({ sandbox, reason, free }: Extract<Claimed, { granted: false }>): string {
	const why =
		reason === "cleaning"
			? `${sandbox} is being cleaned, which takes a few minutes`
			: `Another session is using ${sandbox}, and only one may at a time`;
	const [other] = free;
	if (other === undefined) {
		return (
			`${why}. Nothing was run, and no other sandbox is free. Stop here and tell the people in this session. ` +
			"A sandbox is free about ten minutes after its session is archived. Don't keep trying, and don't work elsewhere."
		);
	}
	const location = JSON.stringify({ machine: other.machine, folder: "/home/pi" });
	return (
		`${why}. Nothing was run. ${other.name} is free: move there with ${MOVE} and the location ${location}, ` +
		"tell the people in this session, then start again there. None of this sandbox's files are in that one."
	);
}
