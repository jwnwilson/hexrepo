// The plugins' entries in the coding app's sidebar, together above the sessions, with a line below them. Pi Roam lists
// the board among the sessions, and the Automations plugin puts itself below them. Neither can be moved, so both are
// drawn here, and hidden there only while they show here: a new version that names them differently shows them twice
// rather than not at all.
import { SideNavigation } from "@earendil-works/elanor-react";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { useMessages } from "@earendil-works/pi-roam/v1/web";
import { type CodingRailSection, type RailModel, RailRowView } from "@earendil-works/pi-roam/v1/web/coding";
import { BoardKind } from "./contract.ts";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";
import styles from "./rail-plugins.module.css";
import { useStyles } from "./styles.ts";

type RailProps = { readonly root: WorkspaceId; readonly model: RailModel };

/** The Automations plugin's section. It draws nothing until there is a schedule. */
const AUTOMATIONS = "badlogic.automation.automations";

/** Below Search (2). */
export const PLUGINS_SECTION: CodingRailSection = {
	slot: "header",
	part: tasksPlugin.id("plugins"),
	order: 3,
	component: PluginsSection,
};

function PluginsSection({ root, model }: RailProps) {
	const { t } = useMessages(messages);
	const board = useBoardRow({ root, model });
	const Automations = model.sections.find(({ part }) => part === AUTOMATIONS)?.component;
	// Not in the folds of a project, which offer to disable the board there or enable it again
	const moved = [
		...(board
			? [`[data-coding-places] [data-coding-item="${CSS.escape(board.thing)}"]:not([data-coding-folded])`]
			: []),
		...(Automations ? [`[data-coding-section="${AUTOMATIONS}"]`] : []),
	];
	useStyles(moved.map((entry) => `${entry} { display: none; }`).join(""));
	return (
		<>
			{/* biome-ignore lint/a11y/useSemanticElements: a fieldset is for forms */}
			<div aria-label={t("plugins")} className={styles.plugins} role="group">
				{board ? (
					<SideNavigation.Root aria-label={t("app")}>
						<SideNavigation.List>
							<SideNavigation.Item>
								<RailRowView model={model} row={board} />
							</SideNavigation.Item>
						</SideNavigation.List>
					</SideNavigation.Root>
				) : null}
				{Automations ? <Automations model={model} root={root} /> : null}
			</div>
			<hr className={styles.end} data-plugins-end="" />
		</>
	);
}

/** The board's own row, as Pi Roam lists it at the top of the sessions. */
function useBoardRow({ root, model }: RailProps) {
	const things = model.things(root, model.rootPath, model.source.useThings(root), model.source.useGrouping());
	return things.kind === "ready" ? things.content.find(({ thingKind }) => thingKind === BoardKind.name) : undefined;
}
