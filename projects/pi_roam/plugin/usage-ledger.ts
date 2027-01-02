// Reads what the Usage plugin counted from that plugin's own database. It offers others only totals or one session at a
// time, and nothing that lists the sessions. The image has the plugin at a fixed commit, and a test reads a real ledger.
import { existsSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { CacheMiss, UsageDay } from "./contract.ts";

const DAY_MS = 86_400_000;
const BUSY_MS = 2000;
/** How long the plugin keeps a day. */
export const KEPT_DAYS = 30;

export type Counted = {
	readonly session: string;
	readonly model: string;
	readonly tokens: number;
	readonly cost: number;
	readonly days: readonly UsageDay[];
};
type Ledger = {
	readonly counted: readonly Counted[];
	/** The newest first. */
	readonly misses: readonly CacheMiss[];
	readonly lastDay: string;
};
type Row = UsageDay & { readonly session: string; readonly model: string };

const dayOf = (time: number) => new Date(time).toISOString().slice(0, 10);

/** What each session and model used in the last `days` days, today included, or nothing without a ledger. */
export function readLedger(dataDir: string, days: number, now = Date.now()): Ledger | undefined {
	const file = join(dataDir, "usage", "ledger.sqlite");
	if (!existsSync(file)) return undefined;
	// Whole days in UTC, as the plugin's own charts
	const first = dayOf(now - (days - 1) * DAY_MS);
	const lastDay = dayOf(now);
	const ledger = new DatabaseSync(file, { readOnly: true, timeout: BUSY_MS });
	try {
		const rows = ledger
			.prepare(
				`SELECT session, provider || '/' || model AS model, day, batches, cache_batches AS cacheBatches, input,
					output, cache_read AS cacheRead, cache_write AS cacheWrite, total AS tokens, cost
				FROM daily_usage WHERE day BETWEEN ? AND ?`,
			)
			.all(first, lastDay) as Row[];
		// The plugin keeps 500 at most
		const misses = ledger
			.prepare(
				`SELECT id, session, timestamp, provider, model, prev_prompt AS prevPromptTokens, rebilled AS reBilledTokens,
					cache_read AS cacheReadTokens, extra_cost AS estimatedExtraCost
				FROM cache_rebills WHERE timestamp >= ? ORDER BY timestamp DESC`,
			)
			.all(Date.parse(first)) as CacheMiss[];
		return { counted: bySession(rows), misses, lastDay };
	} finally {
		ledger.close();
	}
}

const bySession = (rows: readonly Row[]): readonly Counted[] =>
	[...Map.groupBy(rows, ({ session, model }) => JSON.stringify([session, model])).values()].map((own) => ({
		session: own[0]!.session,
		model: own[0]!.model,
		tokens: own.reduce((sum, { tokens }) => sum + tokens, 0),
		cost: own.reduce((sum, { cost }) => sum + cost, 0),
		days: own.map(({ session: _session, model: _model, ...day }) => day),
	}));
