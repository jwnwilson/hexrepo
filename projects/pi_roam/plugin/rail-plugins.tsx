// The plugins' entries in the coding app's sidebar, together above the sessions, with a line below them. Pi Roam lists
// our own entries among the sessions, and the other plugins put themselves elsewhere. None can be moved, so all are
// drawn here, and hidden there only while they show here: a new version that names them differently shows them twice
// rather than not at all.
import { SideNavigation } from "@earendil-works/elanor-react";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { useMessages } from "@earendil-works/pi-roam/v1/web";
import {
	type CodingRailSection,
	type RailModel,
	type RailRow,
	RailRowView,
} from "@earendil-works/pi-roam/v1/web/coding";
import { BoardKind, GoalsKind, ImagesKind, UsageKind } from "./contract.ts";
import { useGoalHere } from "./goals.tsx";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";
import styles from "./rail-plugins.module.css";
import { useStyles } from "./styles.ts";

type RailProps = { readonly root: WorkspaceId; readonly model: RailModel };

/** The other plugins' sections, in this order, and where Pi Roam draws them. */
const OTHERS = [
	// Only the one that isn't in our own group
	{ name: "superdao.automations.open", drawn: "[data-coding-rail-actions] > [data-automations-rail]" },
	{ name: "yassimba.whiteboard.boards", drawn: '[data-coding-rail-actions] > [title="Whiteboards"]' },
] as const;

/** Below Search (2). */
export const PLUGINS_SECTION: CodingRailSection = {
	slot: "header",
	part: tasksPlugin.id("plugins"),
	order: 3,
	component: PluginsSection,
};

function PluginsSection({ root, model }: RailProps) {
	const { t } = useMessages(messages);
	const { board, usage, goals, images } = useOwnRows({ root, model });
	const others = OTHERS.flatMap(({ name, drawn }) => {
		const section = model.sections.find(({ part }) => part === name);
		return section ? [{ name, drawn, Section: section.component }] : [];
	});
	// Not in the folds of a project, which offer to disable the board there or enable it again
	const moved = [
		...[board, usage, goals, images].flatMap((row) =>
			row ? [`[data-coding-places] [data-coding-item="${CSS.escape(row.thing)}"]:not([data-coding-folded])`] : [],
		),
		...others.map(({ drawn }) => drawn),
	];
	useStyles(moved.map((entry) => `${entry} { display: none; }`).join(""));
	return (
		<>
			{/* biome-ignore lint/a11y/useSemanticElements: a fieldset is for forms */}
			<div aria-label={t("plugins")} className={styles.plugins} data-plugins="" role="group">
				{board ? <OwnEntry label={t("app")} model={model} name="board" row={board} /> : null}
				{others.map(({ name, Section }) => (
					<Section key={name} model={model} root={root} />
				))}
				{usage ? <OwnEntry label={t("usage")} model={model} name="usage" row={usage} /> : null}
				{goals ? <GoalsEntry label={t("goals")} model={model} name="goals" row={goals} /> : null}
				{images ? <OwnEntry label={t("images")} model={model} name="images" row={images} /> : null}
			</div>
			<hr className={styles.end} data-plugins-end="" />
		</>
	);
}

type OwnEntryProps = {
	readonly label: string;
	readonly model: RailModel;
	readonly name: string;
	readonly row: RailRow;
};

function OwnEntry({ label, model, name, row }: OwnEntryProps) {
	return (
		<SideNavigation.Root aria-label={label} data-plugin={name}>
			<SideNavigation.List>
				<SideNavigation.Item>
					<RailRowView model={model} row={row} />
				</SideNavigation.Item>
			</SideNavigation.List>
		</SideNavigation.Root>
	);
}

/** Leads to the open session's goal, if there is one. */
function GoalsEntry({ model, ...entry }: OwnEntryProps) {
	const here = useGoalHere();
	return <OwnEntry {...entry} model={here === undefined ? model : { ...model, linkOf: () => here }} />;
}

/** The rows of our own entries, as Pi Roam lists them at the top of the sessions. */
function useOwnRows({ root, model }: RailProps) {
	const things = model.things(root, model.rootPath, model.source.useThings(root), model.source.useGrouping());
	const rowOf = (kind: string) =>
		things.kind === "ready" ? things.content.find(({ thingKind }) => thingKind === kind) : undefined;
	return {
		board: rowOf(BoardKind.name),
		usage: rowOf(UsageKind.name),
		goals: rowOf(GoalsKind.name),
		images: rowOf(ImagesKind.name),
	};
}
