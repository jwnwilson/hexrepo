// Suggested replies under the composer: when the session's agent has finished its reply and the reply ends with suggestions
// (`suggestions-text.ts`), each is a box to click, which sends it as the next message. Nothing shows while it works, after a
// message of the person's, or in a reply that was stopped, so a box is only ever for the answer just given.
import { type FacetSelf, type SessionId, uuidv7 } from "@earendil-works/pi-roam/v1";
import type { ConversationKey } from "@earendil-works/pi-roam/v1/harness";
import { AgentConversation, type SessionSummary } from "@earendil-works/pi-roam/v1/sessions";
import { type ConversationView, useAction, useHeld, useMessages, useWorkspace } from "@earendil-works/pi-roam/v1/web";
import { type ComposerButtonProps, composerPart } from "@earendil-works/pi-roam/v1/web/transcript";
import { useState } from "react";
import { messages } from "./messages.ts";
import { tasksPlugin } from "./plugin.ts";
import styles from "./suggestions.module.css";
import { parseSuggestions } from "./suggestions-text.ts";

const ACTIVITY = ["activity"] as const;
const VIEW = ["view"] as const;

export function suggestions(self: FacetSelf): void {
	composerPart(self, { slot: "below", part: tasksPlugin.id("suggestions"), component: SuggestedReplies });
}

/** The boxes under a session's composer (see the file's head); none outside a session. */
function SuggestedReplies({ where }: ComposerButtonProps) {
	const { session, conversation } = where;
	if (session === undefined || conversation === undefined) return null;
	return <Offered session={session} conversation={conversation} />;
}

function Offered({ session, conversation }: { readonly session: SessionId; readonly conversation: ConversationKey }) {
	const { t } = useMessages(messages);
	const [failed, setFailed] = useState(false);
	const activity = useWorkspace(session, ACTIVITY);
	const summary = activity.kind === "ready" ? (activity.held.data.activity.summary as SessionSummary | null) : null;
	// Only once the agent has answered and has stopped working: the feed is held for that alone
	const isIdle = summary !== null && summary.run === "idle" && summary.answeredAt > 0;
	const hold = useHeld(AgentConversation, isIdle ? { session, conversation } : undefined, VIEW);
	const action = useAction(hold.kind === "ready" ? hold.held : undefined);
	const sender = hold.kind === "ready" ? hold.held.can.send : undefined;
	const replies = hold.kind === "ready" ? suggestionsOf(hold.held.data.view as ConversationView | null) : [];
	if (sender === undefined || replies.length === 0) return null;

	const send = async (text: string) => {
		setFailed(false);
		// A second press while this one runs does nothing
		const result = await action.run((ctx) =>
			sender.submit({ parts: [text], whenBusy: "followUp", requestId: uuidv7() }, ctx),
		);
		if (result.kind === "failed") setFailed(true);
	};
	return (
		<div className={styles.row} data-suggested-replies="">
			{replies.map((text) => (
				<button
					className={styles.box}
					data-suggestion=""
					disabled={action.pending}
					key={text}
					onClick={() => void send(text)}
					type="button"
				>
					{text}
				</button>
			))}
			{/* Always there, or a screen reader may miss the first message */}
			<output className={styles.status}>{failed ? t("sendFailed") : null}</output>
		</div>
	);
}

/** The suggestions the newest entry ends with, if it is a finished reply; none after the person's own message. */
function suggestionsOf(view: ConversationView | null): readonly string[] {
	const entries = view?.entries ?? [];
	const last = entries.findLast((entry) => entry.kind === "pi.user" || entry.kind === "pi.assistant");
	if (last?.kind !== "pi.assistant") return [];
	const message = last.model?.[0];
	if (message?.role !== "assistant" || message.stopReason !== "stop") return [];
	const text = message.content.map((part) => (part.type === "text" ? part.text : "")).join("");
	return parseSuggestions(text);
}
