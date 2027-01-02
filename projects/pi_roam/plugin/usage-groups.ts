// Adds up the usage for the page's table. Plain rules, without Pi Roam.
import type { UsageRow } from "./contract.ts";

export const GROUPINGS = ["project", "person", "session", "model"] as const;
export type Grouping = (typeof GROUPINGS)[number];
/** Empty for everything. */
export type Filter = { readonly project: string; readonly person: string };
export type Group = {
	readonly key: string;
	/** Any one of its rows, which says what to call it. */
	readonly sample: UsageRow;
	readonly tokens: number;
	readonly cost: number;
	/** Of the cost, or of the tokens if nothing has a cost. */
	readonly share: number;
};

/** By ID, because two projects or people can have the same name. */
const KEYS: Record<Grouping, (row: UsageRow) => string> = {
	project: ({ project }) => (project.kind === "known" ? `known:${project.id}` : project.kind),
	person: ({ starter }) => (starter.kind === "person" ? `person:${starter.id}` : starter.kind),
	// Those that nobody can name are one
	session: ({ session, project }) => (project.kind === "unknown" ? "unknown" : session),
	model: ({ model }) => model,
};

const sum = (rows: readonly UsageRow[], field: "tokens" | "cost") => rows.reduce((total, row) => total + row[field], 0);

/** The most expensive first. */
export function groupsOf(rows: readonly UsageRow[], by: Grouping): readonly Group[] {
	const field = sum(rows, "cost") > 0 ? "cost" : "tokens";
	const total = sum(rows, field);
	return [...Map.groupBy(rows, KEYS[by])]
		.map(([key, own]) => ({
			key,
			sample: own[0]!,
			tokens: sum(own, "tokens"),
			cost: sum(own, "cost"),
			share: total > 0 ? sum(own, field) / total : 0,
		}))
		.sort((one, other) => other.cost - one.cost || other.tokens - one.tokens);
}

export type Option = { readonly key: string; readonly sample: UsageRow };

/** What a filter offers. */
export const optionsOf = (rows: readonly UsageRow[], by: keyof Filter): readonly Option[] =>
	[...Map.groupBy(rows, KEYS[by])].map(([key, own]) => ({ key, sample: own[0]! }));

/** What is filtered by. A choice that no row has, as after a change of days, doesn't count. */
export const filteredBy = (rows: readonly UsageRow[], filter: Filter): readonly (keyof Filter)[] =>
	(["project", "person"] as const).filter((by) => rows.some((row) => KEYS[by](row) === filter[by]));

/** The rows that a filter leaves. */
export function chosen(rows: readonly UsageRow[], filter: Filter): readonly UsageRow[] {
	const wanted = filteredBy(rows, filter);
	return rows.filter((row) => wanted.every((by) => KEYS[by](row) === filter[by]));
}
