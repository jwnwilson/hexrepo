// The columns and their cards.
import { Heading, Link, Text } from "@earendil-works/elanor-react";
import { homePath, useMessages } from "@earendil-works/pi-roam/v1/web";
import { type DragEvent, useState } from "react";
import styles from "./board.module.css";
import { type Calls, Trouble } from "./board-app.tsx";
import { BoardApp, type BoardList, type Card, type Column } from "./contract.ts";
import { messages } from "./messages.ts";
import { usePolled } from "./polling.ts";

type Moving = { readonly card: Card; readonly column: string };

export function BoardView({ calls, everyMs }: { readonly calls: Calls; readonly everyMs: number }) {
	const { t } = useMessages(messages);
	const { value: list, at, problem, change, refresh } = usePolled(calls.list, everyMs);
	const [dragged, setDragged] = useState<Card | null>(null);
	const [moving, setMoving] = useState<Moving | null>(null);
	const [refusal, setRefusal] = useState("");

	const move = async (card: Card, column: Column) => {
		if (column.drop === null) return;
		const to = column.drop;
		setRefusal("");
		setMoving({ card, column: column.title });
		const answer = await change(() => calls.move({ id: card.id, from: card.status, to }));
		if ("error" in answer) setRefusal(answer.message);
		else await refresh();
		setMoving(null);
	};

	const trouble = refusal || problem?.message;
	return (
		<>
			<header className={styles.header}>
				<Heading level={1} size={3}>
					{t("app")}
				</Heading>
				{list !== null && <Text className={styles.quiet}>{list.isOn ? t("serviceOn") : list.notice}</Text>}
			</header>
			{trouble !== undefined && <Trouble message={trouble} at={at} />}
			{list === null && problem === null && <Text>{t("loading")}</Text>}
			{list !== null && isEmpty(list) && <Text>{t("noTasks")}</Text>}
			<div className={styles.columns}>
				{columnsNow(list, moving).map((column) => (
					<ColumnView
						key={column.title}
						column={column}
						dragged={moving === null ? dragged : null}
						onDrag={setDragged}
						onDrop={(card) => void move(card, column)}
					/>
				))}
			</div>
		</>
	);
}

const isEmpty = (list: BoardList) => list.columns.every(({ cards }) => cards.length === 0);

/** The columns with a dragged card where it was dropped, until the server has answered. */
function columnsNow(list: BoardList | null, moving: Moving | null): readonly Column[] {
	if (list === null) return [];
	if (moving === null) return list.columns;
	return list.columns.map((column) => {
		const others = column.cards.filter(({ id }) => id !== moving.card.id);
		const cards = column.title === moving.column ? [{ ...moving.card, note: "" }, ...others] : others;
		return { ...column, cards };
	});
}

type ColumnViewProps = {
	readonly column: Column;
	readonly dragged: Card | null;
	onDrag(card: Card | null): void;
	onDrop(card: Card): void;
};

function ColumnView({ column, dragged, onDrag, onDrop }: ColumnViewProps) {
	const accepts = dragged !== null && column.drop !== null && column.drop !== dragged.status;
	const over = (event: DragEvent) => {
		if (accepts) event.preventDefault();
	};
	const drop = (event: DragEvent) => {
		if (!accepts) return;
		event.preventDefault();
		onDrag(null);
		onDrop(dragged);
	};
	return (
		<section
			aria-label={column.title}
			className={styles.column}
			data-accepts={accepts || undefined}
			onDragOver={over}
			onDrop={drop}
		>
			<Heading level={2} size={5}>
				{column.title} <span className={styles.quiet}>{column.cards.length}</span>
			</Heading>
			{column.cards.map((card) => (
				<Link
					key={card.id}
					variant="inherit"
					className={styles.card}
					href={homePath([card.id], BoardApp)}
					draggable
					onDragStart={() => onDrag(card)}
					onDragEnd={() => onDrag(null)}
				>
					<span className={styles.title}>{card.title}</span>
					{card.note !== "" && <span className={styles.quiet}>{card.note}</span>}
				</Link>
			))}
		</section>
	);
}
