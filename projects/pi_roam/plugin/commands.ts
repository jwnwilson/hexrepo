// Asks the task rules one thing for the board: a program reads the request and writes the answer, one line each.
import { spawn } from "node:child_process";
import { once } from "node:events";
import { text } from "node:stream/consumers";
import type { Problem } from "./contract.ts";
import { killGroup, logLines } from "./program.ts";

const UNAVAILABLE: Problem = { error: "unavailable", message: "Pi Roam couldn't read the tasks. Try again." };

export type BoardOptions = { readonly limitMs: number; log(line: string): void };
export type RunBoard = (request: unknown, signal?: AbortSignal) => Promise<unknown>;

/** Its answers are the program's, or a problem. It never throws. */
export function boardRunner(command: readonly string[], { limitMs, log }: BoardOptions): RunBoard {
	return async (request, signal) => {
		const timeout = AbortSignal.timeout(limitMs);
		const limit = signal === undefined ? timeout : AbortSignal.any([signal, timeout]);
		try {
			const answer: unknown = JSON.parse(await outputOf(command, `${JSON.stringify(request)}\n`, limit, log));
			if (isAnswer(answer)) return answer;
			log("The board's program gave an unexpected answer");
		} catch (error) {
			// Not the output, which holds the owner's tasks
			log(`The board's program failed: ${error instanceof SyntaxError ? "no answer" : String(error)}`);
		}
		return UNAVAILABLE;
	};
}

const isAnswer = (value: unknown) => typeof value === "object" && value !== null && ("ok" in value || "error" in value);

async function outputOf(
	[program = "", ...args]: readonly string[],
	input: string,
	limit: AbortSignal,
	log: (line: string) => void,
): Promise<string> {
	limit.throwIfAborted();
	const child = spawn(program, args, { detached: true, stdio: ["pipe", "pipe", "pipe"] });
	const end = () => killGroup(child.pid);
	limit.addEventListener("abort", end, { once: true });
	// It may end before it reads its request
	child.stdin.on("error", () => {});
	// Not as an argument, which other programs could read
	child.stdin.end(input);
	const output = text(child.stdout);
	const logged = logLines(child.stderr, log);
	try {
		// Fails if the program can't be started
		await once(child, "exit");
	} finally {
		// Anything it left behind would keep its output open
		end();
		limit.removeEventListener("abort", end);
	}
	await logged;
	limit.throwIfAborted();
	return output;
}
