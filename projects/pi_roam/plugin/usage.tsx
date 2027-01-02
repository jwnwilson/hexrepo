// Shows the Usage plugin's pane as a page of its own, because that plugin only offers it beside a session. Pi Roam lists
// every plugin's panes, so nothing of the plugin is copied here.
import type { SessionId } from "@earendil-works/pi-roam/v1";
import { MonitoringIcon, NotAvailable, useRegistry } from "@earendil-works/pi-roam/v1/web";
import { SessionParts, type SidePartProps } from "@earendil-works/pi-roam/v1/web/transcript";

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

export function UsagePage() {
	const pane = useRegistry(SessionParts)?.find(({ part }) => part === PANE);
	if (pane?.slot !== "side") return <NotAvailable />;
	const Pane = pane.component;
	return <Pane conversation={NO_CONVERSATION} onPiece={stay} piece={NO_PIECE} session={NO_SESSION} />;
}
