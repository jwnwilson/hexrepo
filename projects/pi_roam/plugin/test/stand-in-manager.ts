// Stands in for the service in `projects/pi_roam/manager`, whose own tests check what it answers.
import { once } from "node:events";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import type { Pool, PoolSettings } from "../contract.ts";

const SIZE = { memoryUsedMb: 7, dockerMemoryUsedMb: 50 };

export class StandInManager {
	settings: PoolSettings = { number: 2, memoryGb: 4, cpus: 4 };
	/** What each has until it restarts. */
	memory = new Map<string, number>();
	/** Every change that was asked for. */
	changes: string[] = [];
	/** Those that are still starting. */
	starting: readonly string[] = [];
	isDown = false;
	/** Saves a change, and then fails. */
	isHalfDone = false;
	readonly #server: Server = createServer(async (request, response) => {
		let body = "";
		for await (const piece of request) body += piece;
		const answer = this.isDown ? undefined : this.#answer(`${request.method} ${request.url}`, body);
		if (this.isHalfDone && request.method === "PUT") this.isDown = true;
		response
			.writeHead(answer === undefined || this.isDown ? 502 : 200)
			.end(JSON.stringify(this.isDown ? { error: "No answer" } : answer));
	});

	async start(): Promise<void> {
		this.#server.listen(0, "127.0.0.1");
		await once(this.#server, "listening");
		process.env.SANDBOX_MANAGER_URL = `http://127.0.0.1:${(this.#server.address() as AddressInfo).port}`;
	}

	stop(): void {
		delete process.env.SANDBOX_MANAGER_URL;
		this.#server.close();
		this.#server.closeAllConnections();
	}

	pool(): Pool {
		const sandboxes = Array.from({ length: this.settings.number }, (_none, index) => {
			const name = `sandbox-${index}`;
			const memoryGb = this.memory.get(name) ?? this.settings.memoryGb;
			const isReady = !this.starting.includes(name);
			return { name, ...SIZE, isReady, memoryGb, isUpToDate: memoryGb === this.settings.memoryGb };
		});
		return { settings: this.settings, nodeMemoryGb: 15.6, otherMemoryGb: 3.5, sandboxes };
	}

	#answer(asked: string, body: string): object {
		if (asked === "GET /sandboxes") return this.pool();
		this.changes = [...this.changes, `${asked} ${body}`.trim()];
		if (asked === "PUT /settings") {
			this.memory = new Map(this.pool().sandboxes.map(({ name, memoryGb }) => [name, memoryGb!]));
			this.settings = JSON.parse(body);
		} else {
			this.memory.delete(asked.split("/")[2]!);
		}
		return {};
	}
}
