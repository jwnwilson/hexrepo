// Asks the service that may restart and resize the sandboxes. Its code is in `projects/pi_roam/manager`, and Pi Roam
// has no such right itself, because its agents could use it too.
import { checkValue } from "@earendil-works/pi-roam/v1";
import { Pool, type PoolSettings } from "./contract.ts";

const ADDRESS = "http://sandbox-manager:8012";
const LOOK_LIMIT_MS = 10_000;
const CHANGE_LIMIT_MS = 30_000;

/** Each call throws if the service refuses or doesn't answer. */
export type Manager = {
	readonly look: (signal: AbortSignal) => Promise<Pool>;
	readonly configure: (settings: PoolSettings, signal: AbortSignal) => Promise<void>;
	readonly restart: (name: string, signal: AbortSignal) => Promise<void>;
};

/** Tests give another address. */
export function sandboxManager(address = process.env.SANDBOX_MANAGER_URL ?? ADDRESS): Manager {
	const ask = async (path: string, limitMs: number, signal: AbortSignal, init: RequestInit = {}): Promise<unknown> => {
		const limited = AbortSignal.any([signal, AbortSignal.timeout(limitMs)]);
		const answer = await fetch(`${address}${path}`, { ...init, signal: limited });
		if (!answer.ok) throw new Error(`The sandbox manager answered ${answer.status}`);
		return answer.json();
	};
	return {
		look: async (signal) => {
			const pool = await ask("/sandboxes", LOOK_LIMIT_MS, signal);
			if (checkValue(Pool, pool) !== undefined) throw new Error("The sandbox manager answered something else");
			return pool as Pool;
		},
		configure: async ({ number, memoryGb, cpus }, signal) => {
			const body = JSON.stringify({ number, memoryGb, cpus });
			await ask("/settings", CHANGE_LIMIT_MS, signal, { method: "PUT", body });
		},
		restart: async (name, signal) => {
			await ask(`/sandboxes/${encodeURIComponent(name)}/restart`, CHANGE_LIMIT_MS, signal, { method: "POST" });
		},
	};
}
