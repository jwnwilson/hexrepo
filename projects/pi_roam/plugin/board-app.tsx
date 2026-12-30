// The board's page: the board, or one task over it.
import { Container, Text } from "@earendil-works/elanor-react";
import { useMessages } from "@earendil-works/pi-roam/v1/web";
import styles from "./board.module.css";
import { BoardView } from "./board-view.tsx";
import type { Answer, Edit, Move, Reply } from "./contract.ts";
import { messages } from "./messages.ts";
import { REFRESH_MS } from "./polling.ts";
import { TaskView } from "./task-view.tsx";

/** What the page asks the server. They answer with a problem instead of throwing. */
export type Calls = {
	list(): Promise<Answer<"list">>;
	read(id: string): Promise<Answer<"task">>;
	save(edit: Edit): Promise<Answer<"task">>;
	move(move: Move): Promise<Answer<"moved">>;
	reply(reply: Reply): Promise<Answer<"task">>;
};

export type BoardScreenProps = {
	readonly calls: Calls;
	/** The open task's ID. */
	readonly task: string | null;
	readonly everyMs?: number;
};

export function BoardScreen({ calls, task, everyMs = REFRESH_MS }: BoardScreenProps) {
	return (
		<Container>
			<div className={styles.page}>
				{task === null ? (
					<BoardView calls={calls} everyMs={everyMs} />
				) : (
					<TaskView key={task} id={task} calls={calls} everyMs={everyMs} />
				)}
			</div>
		</Container>
	);
}

/** Says what went wrong, and how old what is still shown is. */
export function Trouble({ message, at }: { readonly message: string; readonly at: Date | null }) {
	const { t } = useMessages(messages);
	const time = at?.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
	return (
		<Text role="alert" className={styles.trouble}>
			{message} {time !== undefined && t("updated", time)}
		</Text>
	);
}
