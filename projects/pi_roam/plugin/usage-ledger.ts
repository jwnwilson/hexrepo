// Reads what the Usage plugin counted from that plugin's own database. It offers others only totals or one session at a
// time, and nothing that lists the sessions. The image has the plugin at a fixed commit, and a test reads a real ledger.
import { existsSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

const DAY_MS = 86_400_000;
const BUSY_MS = 2000;
/** How long the plugin keeps a day. */
export const KEPT_DAYS = 30;

export type Counted = {
	readonly session: string;
	readonly model: string;
	readonly tokens: number;
	readonly cost: number;
};

/** The tokens and cost of each session and model in the last `days` days, today included, or nothing without a ledger. */
export function readLedger(dataDir: string, days: number, now = Date.now()): readonly Counted[] | undefined {
	const file = join(dataDir, "usage", "ledger.sqlite");
	if (!existsSync(file)) return undefined;
	// Whole days in UTC, as the plugin's own charts
	const first = new Date(now - (days - 1) * DAY_MS).toISOString().slice(0, 10);
	const ledger = new DatabaseSync(file, { readOnly: true, timeout: BUSY_MS });
	try {
		return ledger
			.prepare(
				`SELECT session, provider || '/' || model AS model, SUM(total) AS tokens, SUM(cost) AS cost
				FROM daily_usage WHERE day >= ? GROUP BY session, provider, model`,
			)
			.all(first) as Counted[];
	} finally {
		ledger.close();
	}
}
