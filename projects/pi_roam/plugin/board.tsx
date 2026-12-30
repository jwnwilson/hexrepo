// Shows OpenHands' task board inside Pi Roam.
import { homePath, navigate } from "@earendil-works/pi-roam/v1/web";
import { useLayoutEffect, useRef } from "react";
import styles from "./board.module.css";
import { type Ask, type Memory, openPage, STYLES } from "./board-page.js";
import { BoardApp } from "./contract.ts";

type BoardPageProps = {
	readonly ask: Ask;
	/** The open task's ID. */
	readonly task: string | null;
	readonly memory: Memory;
};

const address = (task: string | null) => homePath(task === null ? [] : [task], BoardApp);

export function BoardPage({ ask, task, memory }: BoardPageProps) {
	const container = useRef<HTMLDivElement>(null);
	useStyles();
	useLayoutEffect(() => {
		if (container.current === null) return;
		return openPage({ container: container.current, task, memory, ask, address, navigate });
	}, [ask, task, memory]);
	return <div ref={container} className={styles.page} />;
}

/** Pi Roam blocks style elements, which OpenHands uses, but not a sheet that is made here. */
function useStyles() {
	useLayoutEffect(() => {
		const sheet = new CSSStyleSheet();
		sheet.replaceSync(STYLES);
		document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
		return () => {
			document.adoptedStyleSheets = document.adoptedStyleSheets.filter((other) => other !== sheet);
		};
	}, []);
}
