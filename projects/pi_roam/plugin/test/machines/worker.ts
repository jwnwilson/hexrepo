// The same machines for an agent's own tools: this computer.
import { type Context, contribute, defineFacet } from "@earendil-works/pi-roam/v1";
import { SshHost } from "@earendil-works/pi-roam/v1/ssh";
import { NodeExecutionEnv } from "@earendil-works/pi-roam/v1/worker";
import { MachineEnvs } from "@earendil-works/pi-roam/v1/worker/environments";

const missing = async (..._asked: unknown[]): Promise<never> => {
	throw new Error("Not in these tests");
};

export default defineFacet((host) => {
	contribute(host, "hexrepo.machines.envs", (self) => {
		self.contribute(MachineEnvs, [
			{
				kind: SshHost.name,
				env: async (_machine, _workspace, { folder }, _context: Context) => new NodeExecutionEnv({ cwd: folder }),
				process: missing,
				fetch: missing,
				uploads: missing,
			},
		]);
	});
});
