// The guide to the plugins: what each one does, how to use it, and what to ask an agent for.
import { Button, ButtonLink } from "@earendil-works/elanor-react";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { CodingApp } from "@earendil-works/pi-roam/v1/coding";
import {
	ExpandMoreIcon,
	MenuBookIcon,
	type ThingViewProps,
	useLinks,
	useMessages,
	useSelection,
} from "@earendil-works/pi-roam/v1/web";
import { useState } from "react";
import { type GuideKind, RecentSessions } from "./contract.ts";
import styles from "./guide.module.css";
import { GUIDE, type GuidePlugin } from "./guide-plugins.tsx";
import { messages } from "./messages.ts";

const SESSIONS_SHOWN = 5;
type Session = { readonly row: WorkspaceId; readonly name: string };

/** Pi Roam's book fills more of its space than the icons beside it. With more space around it, it looks as large. */
export function GuideIcon() {
	return (
		<svg aria-hidden="true" height={20} viewBox="-1.5 -1.5 23 23" width={20}>
			<MenuBookIcon size={20} />
		</svg>
	);
}

export function GuidePage({ workspace }: ThingViewProps<typeof GuideKind>) {
	const { t } = useMessages(messages);
	const recent = useSelection(RecentSessions, { workspace });
	// Without them the guide still says how to open a plugin in a session
	const sessions = recent.kind === "ready" ? recent.rows.slice(0, SESSIONS_SHOWN) : [];
	return (
		<div className={styles.page}>
			<p className={styles.text}>{t("guideLead")}</p>
			{GUIDE.map((plugin) => (
				<Entry key={plugin.name} plugin={plugin} sessions={sessions} />
			))}
		</div>
	);
}

function Entry({ plugin, sessions }: { readonly plugin: GuidePlugin; readonly sessions: readonly Session[] }) {
	const { name, title, icon: Icon, does, use, asks = [], pane } = plugin;
	return (
		<details className={styles.plugin} data-guide-plugin={name}>
			<summary className={styles.summary}>
				<Icon />
				<span className={styles.name}>
					<strong className={styles.title}>{title}</strong>
					<span className={styles.about}>{does}</span>
				</span>
				<ExpandMoreIcon />
			</summary>
			<div className={styles.more}>
				<ul className={styles.use}>
					{use.map((line) => (
						<li key={line}>{line}</li>
					))}
				</ul>
				{asks.length > 0 ? <Asks asks={asks} /> : null}
				{pane !== undefined && sessions.length > 0 ? <Beside pane={pane} sessions={sessions} /> : null}
			</div>
		</details>
	);
}

type Copied = { readonly ask: string; readonly isCopied: boolean };

function Asks({ asks }: { readonly asks: readonly string[] }) {
	const { t } = useMessages(messages);
	const [last, setLast] = useState<Copied>();
	const copy = async (ask: string) => {
		try {
			await navigator.clipboard.writeText(ask);
			setLast({ ask, isCopied: true });
		} catch {
			// The browser refused
			setLast({ ask, isCopied: false });
		}
	};
	return (
		<>
			<h3 className={styles.heading}>{t("askAgent")}</h3>
			<output className={styles.problem}>{last?.isCopied === false ? t("notCopied") : null}</output>
			<ul className={styles.list}>
				{asks.map((ask) => (
					<li className={styles.ask} key={ask}>
						<span>{ask}</span>
						<Button aria-label={t("copyExample", ask)} hierarchy="secondary" onClick={() => void copy(ask)}>
							{last?.ask === ask && last.isCopied ? t("copied") : t("copy")}
						</Button>
					</li>
				))}
			</ul>
		</>
	);
}

function Beside({ pane, sessions }: { readonly pane: string; readonly sessions: readonly Session[] }) {
	const { t } = useMessages(messages);
	const links = useLinks();
	const addressOf = (workspace: WorkspaceId) =>
		links.href({ kind: "workspace", workspace }, { kind: "app", app: CodingApp, piece: ["~side", pane] });
	return (
		<>
			<h3 className={styles.heading}>{t("besideSession")}</h3>
			<ul className={styles.list} data-guide-sessions="">
				{sessions.map(({ row, name }) => (
					<li key={row}>
						<ButtonLink hierarchy="tertiary" href={addressOf(row)}>
							{name}
						</ButtonLink>
					</li>
				))}
			</ul>
		</>
	);
}
