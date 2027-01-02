// Shows the Usage plugin's pane as a page of its own, because that plugin only offers it beside a session, with our own
// breakdown above it. Pi Roam lists every plugin's panes, so nothing of the plugin is copied here.
import type { SessionId } from "@earendil-works/pi-roam/v1";
import { MonitoringIcon, NotAvailable, type ThingViewProps, useRegistry } from "@earendil-works/pi-roam/v1/web";
import { SessionParts, type SidePartProps } from "@earendil-works/pi-roam/v1/web/transcript";
import type { UsageKind } from "./contract.ts";
import styles from "./usage-breakdown.module.css";
import { UsageBreakdown } from "./usage-breakdown.tsx";

const PANE = "rcarmo.usage.pane";

// It only uses these to send its figures to a session's agent, and leaves that out when they're empty
const NO_SESSION = "" as SessionId;
const NO_CONVERSATION = "" as SidePartProps<undefined>["conversation"];
const NO_PIECE: readonly string[] = [];
const stay = () => {};

/** Pi Roam's chart icon leaves more space around itself than the icons beside it. Without that space it looks as large. */
export function UsageIcon() {
	return (
		<svg aria-hidden="true" height={20} viewBox="1.5 1.5 17 17" width={20}>
			<MonitoringIcon size={20} />
		</svg>
	);
}

export function UsagePage({ held }: ThingViewProps<typeof UsageKind>) {
	const pane = useRegistry(SessionParts)?.find(({ part }) => part === PANE);
	if (pane?.slot !== "side") return <NotAvailable />;
	const Pane = pane.component;
	return (
		<div className={styles.page}>
			<UsageBreakdown held={held} />
			<div className={styles.pane}>
				<Pane conversation={NO_CONVERSATION} onPiece={stay} piece={NO_PIECE} session={NO_SESSION} />
			</div>
		</div>
	);
}
