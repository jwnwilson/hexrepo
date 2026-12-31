// The Fork button under each finished answer, and the line in a fork that says where it came from.
import { IconButton, Tooltip } from "@earendil-works/elanor-react";
import { type FacetSelf, type SessionId, sessionOf } from "@earendil-works/pi-roam/v1";
import {
	CallSplitIcon,
	Components,
	componentOf,
	type Held,
	useAction,
	useHeld,
	useLinks,
	useMessages,
	useNarrowViewport,
} from "@earendil-works/pi-roam/v1/web";
import { useRoute } from "@earendil-works/pi-roam/v1/web/kit";
import {
	AnswerFoot,
	type AnswerFootProps,
	type EntryRendererProps,
	entryRenderer,
} from "@earendil-works/pi-roam/v1/web/transcript";
import { useState } from "react";
import { ForkNote, SessionForks } from "./contract.ts";
import styles from "./fork.module.css";
import { messages } from "./messages.ts";

const NOTHING = [] as const;
/** Pi Roam names an answer by the time it was given: `a:<time>`. */
const ANSWER_KEY = /^a:(\d+)$/;

export function forks(self: FacetSelf): void {
	self.contribute(Components, [componentOf(AnswerFoot, ForkableFoot, { replaces: true })]);
	entryRenderer(self, ForkNote, ForkLine);
}

/** Pi Roam's own row, with Fork in it for the owner. */
function ForkableFoot(props: AnswerFootProps) {
	const { BuiltIn, answer, quoteButton } = props;
	const route = useRoute();
	const hold = useHeld(SessionForks, {}, NOTHING);
	const answeredAt = ANSWER_KEY.exec(answer.key)?.[1];
	const isInSession = route.kind === "target" && route.target.kind === "workspace";
	if (!isInSession || answeredAt === undefined || hold.kind !== "ready") return <BuiltIn {...props} />;
	const session = sessionOf(route.target.workspace);
	const button = <ForkButton held={hold.held} session={session} answeredAt={Number(answeredAt)} />;
	return (
		<BuiltIn
			{...props}
			quoteButton={
				<>
					{quoteButton}
					{button}
				</>
			}
		/>
	);
}

type ForkButtonProps = {
	readonly held: Held<typeof SessionForks>;
	readonly session: SessionId;
	readonly answeredAt: number;
};

function ForkButton({ held, session, answeredAt }: ForkButtonProps) {
	const { t } = useMessages(messages);
	const isNarrow = useNarrowViewport();
	const links = useLinks();
	const { pending, run } = useAction(held);
	const [problem, setProblem] = useState<"forkNotFound" | "forkFailed">();
	const fork = async () => {
		setProblem(undefined);
		// A second press while this one runs does nothing
		const result = await run((ctx) => held.plain.fork({ session, answeredAt }, ctx));
		if (result.kind === "busy") return;
		if (result.kind === "failed") setProblem("forkFailed");
		else if ("session" in result.value) links.open({ kind: "workspace", workspace: result.value.session });
		else setProblem(result.value.error === "not_found" ? "forkNotFound" : "forkFailed");
	};
	return (
		<>
			<Tooltip.Root disabled={isNarrow}>
				<Tooltip.Trigger
					render={
						<IconButton aria-label={t("fork")} data-fork="" disabled={pending} onClick={() => void fork()}>
							<CallSplitIcon />
						</IconButton>
					}
				/>
				<Tooltip.Portal>
					<Tooltip.Positioner>
						<Tooltip.Popup>{t("fork")}</Tooltip.Popup>
					</Tooltip.Positioner>
				</Tooltip.Portal>
			</Tooltip.Root>
			{/* Always there, or a screen reader may miss the first message */}
			<output className={styles.status}>{pending || problem ? t(problem ?? "forking") : null}</output>
		</>
	);
}

function ForkLine({ entry }: EntryRendererProps<{ readonly from: SessionId }>) {
	const { t } = useMessages(messages);
	const links = useLinks();
	return (
		<p className={styles.line} data-fork-line="">
			{t("forked")} <a href={links.href({ kind: "workspace", workspace: entry.data.from })}>{t("forkedFrom")}</a>
		</p>
	);
}
