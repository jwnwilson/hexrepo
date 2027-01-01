// SSH machines without SSH, for `sandboxes.test.ts`. They have this computer's files, and the test answers their
// commands. Pi Roam uses the first connector of a kind by plugin name, and this one's name is before `pi.ssh`.
import { type Context, contribute, defineFacet, type FolderPath } from "@earendil-works/pi-roam/v1";
import { NodeExecutionEnv } from "@earendil-works/pi-roam/v1/server";
import { MachineHosts } from "@earendil-works/pi-roam/v1/server/environments";
import { SshHost } from "@earendil-works/pi-roam/v1/ssh";

/** A command's exit code. A throw is a machine that can't be reached. */
export type RunCommand = (machine: string, command: readonly string[], signal: AbortSignal) => Promise<number>;

/** The test and this plugin are in one process, but not from one module. */
export const RUN = Symbol.for("hexrepo.machines.run");

class TestEnv extends NodeExecutionEnv {
	readonly #machine: string;

	constructor(machine: string, cwd: string) {
		super({ cwd });
		this.#machine = machine;
	}

	override async exec(command: string | readonly string[], _options: unknown, context: Context) {
		const run = (globalThis as unknown as Record<symbol, RunCommand>)[RUN]!;
		const words = typeof command === "string" ? ["a shell", command] : command;
		const exitCode = await run(this.#machine, words, context.abortSignal ?? new AbortController().signal);
		return { ok: true as const, value: { exitCode } };
	}
}

export default defineFacet((host) => {
	contribute(host, "hexrepo.machines.connector", (self) => {
		self.contribute(MachineHosts, {
			kind: SshHost.name,
			connect: async (machine) => {
				const home = process.env.TMPDIR ?? "/tmp";
				const env = new TestEnv(machine, home);
				const folder = home as FolderPath;
				return {
					host: {
						env,
						home: folder,
						hidden: [],
						platform: "posix",
						uploads: home,
						fetch,
					},
					close: () => {},
				};
			},
		});
	});
});
