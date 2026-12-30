// Puts the task board into Pi Roam's page: an app, and its tile on Home.
import { defineFacet, Translations } from "@earendil-works/pi-roam/v1";
import {
	type AppProps,
	appView,
	BuildIcon,
	type Held,
	homePath,
	NotAvailable,
	type RouteShape,
	useAction,
	useHeld,
	useMessages,
} from "@earendil-works/pi-roam/v1/web";
import { type HomeTileProps, homePart, type PixelGlyph } from "@earendil-works/pi-roam/v1/web/home";
import { useLayoutEffect, useMemo } from "react";
import { BoardScreen, type Calls } from "./board-app.tsx";
import { BoardApp, type Problem, TaskBoard } from "./contract.ts";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";

type Place = { readonly task: string | null };
const NOTHING = [] as const;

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
	appView(self, {
		id: BoardApp,
		title: messages.message("app"),
		icon: BuildIcon,
		component: Board,
		route: boardRoute,
	});
	homePart(self, { slot: "tile", part: tasksPlugin.id("tile"), component: BoardTile });
	self.contribute(Translations, messages.translations);
});

/** Only for the owner: nobody else may hold the board. */
export function BoardTile({ onTile }: HomeTileProps) {
	const { t } = useMessages(messages);
	const mayOpen = useHeld(TaskBoard, {}, NOTHING).kind === "ready";
	const title = t("app");
	useLayoutEffect(() => {
		onTile(mayOpen ? { title, glyph: COLUMNS, path: homePath([], BoardApp) } : null);
	}, [onTile, mayOpen, title]);
	return null;
}

function Board({ route }: AppProps<Place>) {
	const hold = useHeld(TaskBoard, {}, NOTHING);
	if (hold.kind === "loading") return null;
	if (hold.kind !== "ready") return <NotAvailable />;
	return <OwnersBoard held={hold.held} task={route.value.task} />;
}

type OwnersBoardProps = { readonly held: Held<typeof TaskBoard>; readonly task: string | null };

function OwnersBoard({ held, task }: OwnersBoardProps) {
	const { t } = useMessages(messages);
	// Not `run`, because a refresh may be under way when the owner sends something
	const { overlap } = useAction(held);
	const { plain: board } = held;
	const lost = t("notReached");
	const calls = useMemo((): Calls => {
		const reach = async <T,>(call: Parameters<typeof overlap<T>>[0]): Promise<T | Problem> => {
			const result = await overlap(call);
			return result.kind === "done" ? result.value : { error: "unavailable", message: lost };
		};
		return {
			list: () => reach((ctx) => board.list({}, ctx)),
			read: (id) => reach((ctx) => board.read({ id }, ctx)),
			save: (edit) => reach((ctx) => board.save(edit, ctx)),
			move: (move) => reach((ctx) => board.move(move, ctx)),
			reply: (reply) => reach((ctx) => board.reply(reply, ctx)),
		};
	}, [overlap, board, lost]);
	return <BoardScreen calls={calls} task={task} />;
}
