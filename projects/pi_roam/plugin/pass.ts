// Runs the task rules, one pass at a time. Each pass is a program that writes a question per line and reads its answer.
import { spawn } from "node:child_process";
import { once } from "node:events";
import { access } from "node:fs/promises";
import { createInterface } from "node:readline";
import type { Readable } from "node:stream";
import { setTimeout as pause } from "node:timers/promises";

const PASS_LIMIT_MS = 5 * 60_000;

export type PassOptions = {
	answer(question: unknown): Promise<unknown>;
	log(line: string): void;
};

export type LoopOptions = PassOptions & {
	readonly command: readonly string[];
	/** A file that exists once the rules can run. */
	readonly settings: string;
	readonly pauseMs: number;
};

/** Runs passes until `signal` ends, which also ends the one under way. */
export async function keepRunning(options: LoopOptions, signal: AbortSignal): Promise<void> {
	const { command, settings, pauseMs, log } = options;
	let wasReady = true;
	while (!signal.aborted) {
		const isReady = await access(settings).then(
			() => true,
			() => false,
		);
		if (isReady) await runPass(command, options, signal);
		else if (wasReady) log("No Notion settings, so nothing runs");
		wasReady = isReady;
		await pause(pauseMs, undefined, { signal }).catch(() => {});
	}
}

/** The program's exit code, or `null` if it was ended or never started. It never throws. */
export async function runPass(
	command: readonly string[],
	{ answer, log }: PassOptions,
	signal: AbortSignal,
): Promise<number | null> {
	const [program, ...args] = command;
	if (program === undefined || signal.aborted) return null;
	// A process group of its own, so that what it started ends with it
	const child = spawn(program, args, { detached: true, stdio: ["pipe", "pipe", "pipe"] });
	const end = () => {
		if (child.pid !== undefined) killGroup(child.pid);
	};
	const limit = AbortSignal.any([signal, AbortSignal.timeout(PASS_LIMIT_MS)]);
	limit.addEventListener("abort", end, { once: true });
	const exited = once(child, "exit").then(
		([code]) => code as number | null,
		(error: Error) => {
			log(`Could not run the task rules: ${error.message}`);
			return null;
		},
	);
	// The program may be gone before it reads its answer
	child.stdin.on("error", () => {});
	const logged = logLines(child.stderr, log);
	try {
		for await (const line of createInterface({ input: child.stdout })) {
			child.stdin.write(`${JSON.stringify(await answer(JSON.parse(line)))}\n`);
		}
	} catch {
		// Not the line itself, which could be anything
		log("The task rules wrote something that isn't a question");
		end();
	}
	const code = await exited;
	// Anything it left behind would keep the log open
	end();
	await logged;
	limit.removeEventListener("abort", end);
	return code;
}

async function logLines(stream: Readable, log: (line: string) => void): Promise<void> {
	for await (const line of createInterface({ input: stream })) log(line);
}

function killGroup(pid: number): void {
	try {
		process.kill(-pid, "SIGKILL");
	} catch {
		// It has already ended
	}
}
