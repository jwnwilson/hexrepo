// Puts the task board and the Fork button into Pi Roam's page. The coding app lists it in its sidebar and shows it beside that, because it
// is a thing with a view. Its tile on Home opens the same place.
import { defineFacet, idOf, PI_WORKSPACE, Translations } from "@earendil-works/pi-roam/v1";
import { CodingApp } from "@earendil-works/pi-roam/v1/coding";
import {
	BuildIcon,
	ComputerIcon,
	DescriptionIcon,
	type Held,
	NotAvailable,
	type RouteShape,
	type ThingViewProps,
	thingPage,
	useAction,
	useHeld,
	useLinks,
	useMessages,
	useThings,
	useWorkspace,
} from "@earendil-works/pi-roam/v1/web";
import { CodingRailSections } from "@earendil-works/pi-roam/v1/web/coding";
import { type HomeTileProps, homePart, type PixelGlyph } from "@earendil-works/pi-roam/v1/web/home";
import { useCallback, useLayoutEffect } from "react";
import { BoardPage } from "./board.tsx";
import { type Address, type Ask, newMemory } from "./board-page.js";
import {
	BoardKind,
	BoardView,
	GuideKind,
	GuideView,
	SandboxesKind,
	SandboxesView,
	SkillsKind,
	SkillsView,
	TaskBoard,
	UsageKind,
	UsageView,
} from "./contract.ts";
import { forks } from "./fork.tsx";
import { GuideIcon, GuidePage } from "./guide.tsx";
import { messages } from "./messages.ts";
import { notices } from "./notice.tsx";
import { tasksPlugin } from "./plugin.ts";
import { PLUGINS_SECTION } from "./rail-plugins.tsx";
import { SANDBOXES_READ, SandboxesPage } from "./sandbox-list.tsx";
import { SkillsPage } from "./skills-page.tsx";
import { UsageIcon, UsagePage } from "./usage.tsx";

type Place = { readonly task: string | null };
const NOTHING = [] as const;
const INFO = ["info"] as const;
/** What the owner typed lasts as long as the page, so leaving the board and coming back changes nothing. */
const memory = newMemory();

/** Nothing for the board, or the open task's ID. */
const boardRoute: RouteShape<Place> = {
	parse: ([task, ...rest]) => (rest.length > 0 ? undefined : { value: { task: task ?? null }, inner: [] }),
	format: ({ task }) => (task === null ? [] : [task]),
};

/** Three columns of cards. */
const COLUMNS: PixelGlyph = {
	columns: 5,
	cells: [
		[0, 0, "coral"],
		[1, 0, "coral"],
		[2, 0, "coral"],
		[0, 2, "yellow"],
		[1, 2, "yellow"],
		[0, 4, "blue"],
	],
};

export default defineFacet((_host, self) => {
	thingPage(self, BoardKind, {
		title: messages.message("app"),
		icon: BuildIcon,
		views: [{ id: BoardView, title: messages.message("app"), area: "main", component: Board, route: boardRoute }],
	});
	thingPage(self, UsageKind, {
		title: messages.message("usage"),
		icon: UsageIcon,
		views: [{ id: UsageView, title: messages.message("usage"), area: "main", component: UsagePage }],
	});
	thingPage(self, GuideKind, {
		title: messages.message("guide"),
		icon: GuideIcon,
		views: [{ id: GuideView, title: messages.message("guide"), area: "main", component: GuidePage }],
	});
	thingPage(self, SkillsKind, {
		title: messages.message("skillsTitle"),
		icon: DescriptionIcon,
		views: [{ id: SkillsView, title: messages.message("skillsTitle"), area: "main", component: SkillsPage }],
	});
	thingPage(self, SandboxesKind, {
		title: messages.message("sandboxes"),
		icon: ComputerIcon,
		views: [
			{
				id: SandboxesView,
				title: messages.message("sandboxes"),
				area: "main",
				component: SandboxesPage,
				read: SANDBOXES_READ,
			},
		],
	});
	self.contribute(CodingRailSections, [PLUGINS_SECTION]);
	homePart(self, { slot: "tile", part: tasksPlugin.id("tile"), component: BoardTile });
	forks(self);
	notices(self);
	self.contribute(Translations, messages.translations);
});

/** Only for the owner: nobody else may hold the board. */
export function BoardTile({ onTile }: HomeTileProps) {
	const isOwner = useHeld(TaskBoard, {}, NOTHING).kind === "ready";
	useLayoutEffect(() => {
		if (!isOwner) onTile(null);
	}, [onTile, isOwner]);
	return isOwner ? <OwnersTile onTile={onTile} /> : null;
}

function OwnersTile({ onTile }: HomeTileProps) {
	const { t } = useMessages(messages);
	const links = useLinks();
	const pi = useWorkspace(PI_WORKSPACE, INFO);
	const boards = useThings(PI_WORKSPACE, { kind: BoardKind });
	const workspace = pi.kind === "ready" ? pi.held.data.info.workspace : undefined;
	const thing = boards.kind === "ready" && boards.rows[0] ? idOf(BoardKind, boards.rows[0]) : undefined;
	const title = t("app");
	const path =
		workspace && thing ? links.href({ kind: "thing", workspace, thing }, { kind: "app", app: CodingApp }) : undefined;
	useLayoutEffect(() => {
		onTile(path === undefined ? null : { title, glyph: COLUMNS, path });
	}, [onTile, title, path]);
	return null;
}

function Board({ workspace, thing, route }: ThingViewProps<typeof BoardKind, readonly [], Place>) {
	const hold = useHeld(TaskBoard, {}, NOTHING);
	const links = useLinks();
	const address = useCallback(
		(task: string | null) =>
			links.href({ kind: "thing", workspace, thing }, { kind: "piece", piece: boardRoute.format({ task }) }),
		[links, workspace, thing],
	);
	if (hold.kind === "loading") return null;
	if (hold.kind !== "ready") return <NotAvailable />;
	return <OwnersBoard held={hold.held} address={address} task={route.value.task} />;
}

type OwnersBoardProps = {
	readonly held: Held<typeof TaskBoard>;
	readonly address: Address;
	readonly task: string | null;
};

function OwnersBoard({ held, address, task }: OwnersBoardProps) {
	const { t } = useMessages(messages);
	// Not `run`, because a refresh may be under way when the owner sends something
	const { overlap } = useAction(held);
	const { plain: board } = held;
	const lost = t("notReached");
	const ask = useCallback<Ask>(
		async (request) => {
			const result = await overlap((ctx) => board.ask({ request }, ctx));
			return result.kind === "done" ? result.value : { error: "unavailable", message: lost };
		},
		[overlap, board, lost],
	);
	return <BoardPage ask={ask} address={address} task={task} memory={memory} />;
}
