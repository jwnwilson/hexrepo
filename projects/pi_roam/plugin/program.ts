// What running the task rules' programs has in common.
import { createInterface } from "node:readline";
import type { Readable } from "node:stream";

/** Ends a program that has a process group of its own, with everything it started. */
export function killGroup(pid: number | undefined): void {
	if (pid === undefined) return;
	try {
		process.kill(-pid, "SIGKILL");
	} catch {
		// It has already ended
	}
}

export async function logLines(stream: Readable, log: (line: string) => void): Promise<void> {
	for await (const line of createInterface({ input: stream })) log(line);
}
