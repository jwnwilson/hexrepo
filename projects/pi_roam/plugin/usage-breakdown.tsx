// The Usage page: how much each project, person, session or model used, and the charts, for all of them or those chosen.
import { SegmentedControl } from "@earendil-works/elanor-react";
import type { Context, WorkspaceId } from "@earendil-works/pi-roam/v1";
import { type ThingViewProps, useAction, useLinks, useMessages } from "@earendil-works/pi-roam/v1/web";
import { type ReactNode, useEffect, useEffectEvent, useState } from "react";
import type { Breakdown, UsageKind, UsageRow } from "./contract.ts";
import { messages } from "./messages.ts";
import styles from "./usage-breakdown.module.css";
import { UsageCharts } from "./usage-charts.tsx";
import { chosen, type Filter, GROUPINGS, type Group, type Grouping, groupsOf, optionsOf } from "./usage-groups.ts";

const REFRESH_MS = 30_000;
const SHOWN = 20;
const DAYS = [7, 30] as const;
type Days = (typeof DAYS)[number];
const GROUP_WORDS = { project: "byProject", person: "byPerson", session: "bySession", model: "byModel" } as const;
const PROJECT_WORDS = { none: "noProject", unknown: "unknownSession" } as const;
const STARTER_WORDS = { task: "notionTasks", other: "otherStarter", unknown: "unknownSession" } as const;
const ALL: Filter = { project: "", person: "" };

type UsageHeld = ThingViewProps<typeof UsageKind>["held"];

type UsageBreakdownProps = {
	readonly held: UsageHeld;
	/** Shown instead without the Usage plugin, or to those who may not see whose use it was. */
	readonly otherwise: ReactNode;
};

export function UsageBreakdown({ held, otherwise }: UsageBreakdownProps) {
	const read = held.can.read;
	const { overlap, error } = useAction(held);
	const [days, setDays] = useState<Days>(7);
	const [found, setFound] = useState<Breakdown | null>();
	const load = useEffectEvent(async (signal: AbortSignal) => {
		const result = await overlap((ctx: Context) => read!.breakdown({ days }, ctx));
		// Another period may have been chosen meanwhile
		if (result.kind === "done" && !signal.aborted) setFound(result.value.found);
	});
	// biome-ignore lint/correctness/useExhaustiveDependencies: another period is another question
	useEffect(() => {
		const ended = new AbortController();
		void load(ended.signal);
		const timer = setInterval(() => void load(ended.signal), REFRESH_MS);
		return () => {
			ended.abort();
			clearInterval(timer);
		};
	}, [days]);
	if (found === null) return otherwise;
	return <BreakdownCard days={days} found={found} onDays={setDays} problem={error} />;
}

type BreakdownCardProps = {
	readonly days: Days;
	readonly onDays: (days: Days) => void;
	readonly problem?: string | undefined;
	/** Nothing until it is there. */
	readonly found: Breakdown | undefined;
};

export function BreakdownCard({ days, found, onDays, problem }: BreakdownCardProps) {
	const { t } = useMessages(messages);
	const [by, setBy] = useState<Grouping>("project");
	const [filter, setFilter] = useState(ALL);
	const rows = found?.rows;
	return (
		<div className={styles.outer}>
			<section aria-label={t("breakdown")} className={styles.card} data-usage-breakdown="">
				<div className={styles.row}>
					<h2 className={styles.heading}>{t("breakdown")}</h2>
					<SegmentedControl.Root<`${Days}`>
						aria-label={t("period")}
						density="compact"
						onValueChange={([next]) => {
							const wanted = DAYS.find((one) => `${one}` === next);
							if (wanted !== undefined) onDays(wanted);
						}}
						value={[`${days}`]}
					>
						{DAYS.map((one) => (
							<SegmentedControl.Item key={one} value={`${one}`}>
								{t("days", one)}
							</SegmentedControl.Item>
						))}
					</SegmentedControl.Root>
				</div>
				<div className={styles.row}>
					<SegmentedControl.Root<Grouping>
						aria-label={t("groupBy")}
						density="compact"
						onValueChange={([next]) => {
							if (next !== undefined) setBy(next);
						}}
						value={[by]}
					>
						{GROUPINGS.map((one) => (
							<SegmentedControl.Item key={one} value={one}>
								{t(GROUP_WORDS[one])}
							</SegmentedControl.Item>
						))}
					</SegmentedControl.Root>
					<div className={styles.filters}>
						<FilterChoice by="project" filter={filter} onFilter={setFilter} rows={rows ?? []} />
						<FilterChoice by="person" filter={filter} onFilter={setFilter} rows={rows ?? []} />
					</div>
				</div>
				{rows === undefined ? null : <UsageTable by={by} rows={chosen(rows, filter)} />}
				<output className={styles.problem}>{problem}</output>
			</section>
			{found === undefined ? null : <UsageCharts filter={filter} found={found} />}
		</div>
	);
}

type FilterChoiceProps = {
	readonly by: keyof Filter;
	readonly filter: Filter;
	readonly onFilter: (filter: Filter) => void;
	readonly rows: readonly UsageRow[];
};

function FilterChoice({ by, filter, onFilter, rows }: FilterChoiceProps) {
	const { t } = useMessages(messages);
	const nameOf = useNames();
	const options = optionsOf(rows, by)
		.map(({ key, sample }) => ({ key, name: nameOf(by, sample) }))
		.sort((one, other) => one.name.localeCompare(other.name));
	return (
		<select
			aria-label={t(GROUP_WORDS[by])}
			className={styles.select}
			onChange={({ target }) => onFilter({ ...filter, [by]: target.value })}
			value={options.some(({ key }) => key === filter[by]) ? filter[by] : ""}
		>
			<option value="">{t(by === "project" ? "allProjects" : "allPeople")}</option>
			{options.map(({ key, name }) => (
				<option key={key} value={key}>
					{name}
				</option>
			))}
		</select>
	);
}

function UsageTable({ by, rows }: { readonly by: Grouping; readonly rows: readonly UsageRow[] }) {
	const { t } = useMessages(messages);
	const groups = groupsOf(rows, by);
	if (groups.length === 0) return <p className={styles.about}>{t("noUsage")}</p>;
	const rest = groups.slice(SHOWN);
	return (
		<table className={styles.table}>
			<thead>
				<tr>
					<th scope="col">{t(GROUP_WORDS[by])}</th>
					<th scope="col">{t("tokens")}</th>
					<th scope="col">{t("cost")}</th>
					<th scope="col">{t("share")}</th>
				</tr>
			</thead>
			<tbody>
				{groups.slice(0, SHOWN).map(({ key, sample, ...amount }) => (
					<tr key={key}>
						<th scope="row">
							<GroupName by={by} sample={sample} />
						</th>
						<Figures {...amount} />
					</tr>
				))}
				{rest.length > 0 ? (
					<tr>
						<th scope="row">{t("moreGroups", rest.length)}</th>
						<Figures {...totalOf(rest)} />
					</tr>
				) : null}
			</tbody>
			<tfoot>
				<tr>
					<th scope="row">{t("total")}</th>
					<Figures {...totalOf(groups)} />
				</tr>
			</tfoot>
		</table>
	);
}

type Amount = Pick<Group, "tokens" | "cost" | "share">;

const totalOf = (groups: readonly Group[]): Amount =>
	groups.reduce<Amount>(
		(sum, { tokens, cost, share }) => ({
			tokens: sum.tokens + tokens,
			cost: sum.cost + cost,
			share: sum.share + share,
		}),
		{ tokens: 0, cost: 0, share: 0 },
	);

function Figures({ tokens, cost, share }: Amount) {
	const short = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
	const dollars = new Intl.NumberFormat(undefined, {
		style: "currency",
		currency: "USD",
		currencyDisplay: "narrowSymbol",
	});
	const percent = new Intl.NumberFormat(undefined, { style: "percent" });
	return (
		<>
			<td>{short.format(tokens)}</td>
			<td>{dollars.format(cost)}</td>
			<td>{percent.format(share)}</td>
		</>
	);
}

function GroupName({ by, sample }: { readonly by: Grouping; readonly sample: UsageRow }) {
	const links = useLinks();
	const name = useNames()(by, sample);
	if (by !== "session" || !sample.isOpen) return name;
	return <a href={links.href({ kind: "workspace", workspace: sample.session as WorkspaceId })}>{name}</a>;
}

function useNames(): (by: Grouping, row: UsageRow) => string {
	const { t } = useMessages(messages);
	return (by, { project, starter, name, model }) => {
		if (by === "project") return project.kind === "known" ? project.name : t(PROJECT_WORDS[project.kind]);
		if (by === "person") return starter.kind === "person" ? starter.name : t(STARTER_WORDS[starter.kind]);
		if (by === "model") return model;
		return project.kind === "unknown" ? t("unknownSession") : name;
	};
}
