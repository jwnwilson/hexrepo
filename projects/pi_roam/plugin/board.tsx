// Shows OpenHands' task board inside Pi Roam.
import { navigate } from "@earendil-works/pi-roam/v1/web";
import { useLayoutEffect, useRef } from "react";
import styles from "./board.module.css";
import { type Address, type Ask, type Memory, openPage, STYLES } from "./board-page.js";

type BoardPageProps = {
	readonly ask: Ask;
	/** The open task's ID. */
	readonly task: string | null;
	readonly memory: Memory;
	readonly address: Address;
};

export function BoardPage({ ask, task, memory, address }: BoardPageProps) {
	const container = useRef<HTMLDivElement>(null);
	useStyles();
	useLayoutEffect(() => {
		if (container.current === null) return;
		return openPage({ container: container.current, task, memory, ask, address, navigate });
	}, [ask, task, memory, address]);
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
