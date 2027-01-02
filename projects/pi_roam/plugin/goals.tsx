// The Goals entry in the sidebar. A goal belongs to a session, and the Goals plugin shows it beside that. So the entry
// opens it there, or this page to choose a session if none is open.
import { Button, ButtonLink } from "@earendil-works/elanor-react";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { CodingApp } from "@earendil-works/pi-roam/v1/coding";
import { SessionWorkspace } from "@earendil-works/pi-roam/v1/sessions";
import {
	ErrorLine,
	type Links,
	NotAvailable,
	type ThingViewProps,
	useAction,
	useLinks,
	useMessages,
	useSelection,
	useTargetNames,
	useWorkspace,
} from "@earendil-works/pi-roam/v1/web";
import { useRoute } from "@earendil-works/pi-roam/v1/web/kit";
import { type GoalsKind, RecentSessions } from "./contract.ts";
import { messages } from "./messages.ts";
import styles from "./plugin-page.module.css";

const INFO = ["info"] as const;
/** The Goals plugin's pane, as the coding app's addresses name it. */
const PANE = ["~side", "rcarmo.goals.pane"] as const;

const besideSession = (links: Links, session: WorkspaceId) =>
	links.href({ kind: "workspace", workspace: session }, { kind: "app", app: CodingApp, piece: PANE });

/** The address of the open session's goal, or nothing if no session is open. */
export function useGoalHere(): string | undefined {
	const route = useRoute();
	const links = useLinks();
	const target = route.kind === "target" || route.kind === "at" ? route.target : undefined;
	const open = useWorkspace(target?.workspace, INFO);
	const isSession = open.kind === "ready" && open.held.data.info.kind === SessionWorkspace.name;
	return target && isSession ? besideSession(links, target.workspace) : undefined;
}

export function GoalsPage({ workspace }: ThingViewProps<typeof GoalsKind>) {
	const { t } = useMessages(messages);
	const links = useLinks();
	const action = useAction();
	const sessions = useSelection(RecentSessions, { workspace });
	const rows = sessions.kind === "ready" ? sessions.rows : [];
	const places = useTargetNames({ workspaces: rows.map(({ parent }) => parent) });
	if (sessions.kind === "loading") return null;
	if (sessions.kind === "unavailable") return <NotAvailable />;
	if (sessions.kind === "failed") return <ErrorLine text={sessions.error} />;
	return (
		<div className={styles.page}>
			<p className={styles.lead}>{t("goalsLead")}</p>
			<p className={styles.about}>{t("goalsLimit")}</p>
			<h2 className={styles.heading}>{t("chooseSession")}</h2>
			{rows.length === 0 ? <p className={styles.about}>{t("noSessions")}</p> : null}
			<ul className={styles.list} data-goal-sessions="">
				{rows.map(({ row, name, parent }) => (
					<li className={styles.session} key={row}>
						<ButtonLink hierarchy="tertiary" href={besideSession(links, row)}>
							{name}
						</ButtonLink>
						<span className={styles.about}>{places.workspaces.get(parent)?.name}</span>
					</li>
				))}
			</ul>
			{sessions.moreAfter ? (
				<Button
					hierarchy="secondary"
					onClick={() => void action.run((ctx) => sessions.more(ctx))}
					pending={action.pending}
				>
					{t("more")}
				</Button>
			) : null}
			<ErrorLine text={action.error} />
		</div>
	);
}
