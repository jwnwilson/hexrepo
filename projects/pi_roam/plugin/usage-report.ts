// Turns the page's rows into the report that the Usage plugin's charts draw, added up as that plugin does.
import type { UsageReport, UsageTotals } from "rcarmo-plugins/shared/usage-contract.ts";
import type { Breakdown, UsageDay } from "./contract.ts";
import { chosen, type Filter, filteredBy } from "./usage-groups.ts";

const DAY_MS = 86_400_000;
const NOTHING: Omit<UsageDay, "day"> = {
	batches: 0,
	cacheBatches: 0,
	input: 0,
	output: 0,
	cacheRead: 0,
	cacheWrite: 0,
	tokens: 0,
	cost: 0,
};
const FIELDS = Object.keys(NOTHING) as (keyof typeof NOTHING)[];

export function reportOf({ days, lastDay, misses, rows: all }: Breakdown, filter: Filter): UsageReport {
	const rows = chosen(all, filter);
	const last = Date.parse(lastDay);
	const keys = Array.from({ length: days }, (_none, index) =>
		new Date(last - (days - 1 - index) * DAY_MS).toISOString().slice(0, 10),
	);
	const used = rows.flatMap((row) => row.days);
	const byDay = Map.groupBy(used, ({ day }) => day);
	// The charts show a question mark on a day that nothing is known of, which isn't one that the filters leave empty
	const known = new Set(all.flatMap((row) => row.days.map(({ day }) => day)));
	const sessions = new Set(rows.map(({ session }) => session));
	// Without a filter, also those of sessions that have nothing else counted
	const isFiltered = filteredBy(all, filter).length > 0;
	return {
		scope: "instance",
		windowDays: days,
		source: "local",
		remoteAvailable: false,
		remoteConfigured: false,
		remoteLabel: null,
		targetLabel: "",
		startDate: keys[0]!,
		endDate: lastDay,
		generatedAt: "",
		observedFirst: null,
		observedLast: null,
		days: keys.map((day) => ({
			day,
			partial: day === lastDay,
			observed: known.has(day),
			...totalsOf(byDay.get(day) ?? []),
		})),
		series: [...Map.groupBy(rows, ({ model }) => model)]
			.map(([route, own]) => {
				const ownDays = Map.groupBy(
					own.flatMap((row) => row.days),
					({ day }) => day,
				);
				const {
					cacheReportedBatches: _batches,
					writeRatePercent: _rate,
					...totals
				} = totalsOf([...ownDays.values()].flat());
				// A model's own name can have a slash too
				const slash = route.indexOf("/");
				return {
					provider: route.slice(0, slash),
					model: route.slice(slash + 1),
					...totals,
					dailyTokens: keys.map((day) => totalsOf(ownDays.get(day) ?? []).total),
				};
			})
			.sort((one, other) => other.total - one.total),
		instances: [],
		totals: totalsOf(used),
		cacheRebills: misses
			.filter(({ session }) => !isFiltered || sessions.has(session))
			.map((miss) => ({ ...miss, conversation: "", entryId: 0 })),
	};
}

function totalsOf(days: readonly Omit<UsageDay, "day">[]): UsageTotals {
	const { cacheBatches, tokens, ...sum } = days.reduce(
		(total, day) => Object.fromEntries(FIELDS.map((field) => [field, total[field] + day[field]])) as typeof NOTHING,
		NOTHING,
	);
	const promptTokens = sum.input + sum.cacheRead + sum.cacheWrite;
	// Some providers don't say what came from the cache, and a rate of the others alone would mislead
	const isKnown = sum.batches > 0 && cacheBatches === sum.batches && promptTokens > 0;
	const percentOf = (part: number) => (isKnown ? Number(((part / promptTokens) * 100).toFixed(2)) : null);
	return {
		...sum,
		cacheReportedBatches: cacheBatches,
		reasoning: 0,
		total: tokens,
		promptTokens,
		hitRatePercent: percentOf(sum.cacheRead),
		writeRatePercent: percentOf(sum.cacheWrite),
	};
}
