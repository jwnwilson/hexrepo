// One task: its words, its messages, and a reply to the agent.
import { Button, Field, Heading, Input, Link, Text, TextArea } from "@earendil-works/elanor-react";
import { homePath, useMessages, usePageSlot } from "@earendil-works/pi-roam/v1/web";
import { useEffect, useState } from "react";
import styles from "./board.module.css";
import { type Calls, Trouble } from "./board-app.tsx";
import { type Answer, BoardApp, type Message, type TaskDetail } from "./contract.ts";
import {
	changesOf,
	type Draft,
	Drafts,
	isOutdated,
	isUntouched,
	Sendings,
	withoutEdit,
	withoutReply,
} from "./drafts.ts";
import { messages } from "./messages.ts";
import { usePolled } from "./polling.ts";

type TaskViewProps = { readonly id: string; readonly calls: Calls; readonly everyMs: number };
type SetDraft = (change: (draft: Draft) => Draft) => void;

export function TaskView({ id, calls, everyMs }: TaskViewProps) {
	const { t } = useMessages(messages);
	const polled = usePolled(() => calls.read(id), everyMs);
	const { value: task, at, problem, refresh } = polled;
	const [draft, setDraft] = usePageSlot(Drafts, id);
	const [{ isBusy, refusal }, setSending] = usePageSlot(Sendings, id);
	const [wasBusy] = useState(isBusy);
	useEffect(() => {
		// The view that sent it has closed, so this one doesn't get the answer
		if (wasBusy && !isBusy) void refresh();
	}, [wasBusy, isBusy, refresh]);

	/** Shows the task as it is after a change, or why there was none. */
	const run = async (ask: () => Promise<Answer<"task">>) => {
		setSending({ isBusy: true, refusal: "" });
		const answer = await polled.change(ask);
		const now = "ok" in answer ? answer.ok : answer.task;
		if (now !== undefined) polled.show(now);
		// Words that clash get an explanation of their own
		const isClash = now !== undefined && changesOf(draft, now) !== null && isOutdated(draft, now);
		setSending({ isBusy: false, refusal: "ok" in answer || isClash ? "" : answer.message });
		return answer;
	};

	const trouble = refusal || problem?.message;
	return (
		<article className={styles.task}>
			<Link href={homePath([], BoardApp)}>← {t("back")}</Link>
			{trouble !== undefined && <Trouble message={trouble} at={at} />}
			{task === null && problem === null && <Text>{t("loadingTask")}</Text>}
			{task === null && problem !== null && <KeptDraft draft={draft} />}
			{task !== null && (
				<>
					<Words task={task} draft={draft} setDraft={setDraft} isBusy={isBusy} calls={calls} run={run} />
					<Messages task={task} />
					<ReplyBox task={task} draft={draft} setDraft={setDraft} isBusy={isBusy} calls={calls} run={run} />
				</>
			)}
		</article>
	);
}

/** So that nothing typed is lost with a deleted task. */
function KeptDraft({ draft }: { readonly draft: Draft }) {
	const kept = [draft.title, draft.text, draft.reply].filter((text) => text);
	return kept.length === 0 ? null : <Text className={styles.words}>{kept.join("\n\n")}</Text>;
}

type PartProps = {
	readonly task: TaskDetail;
	readonly draft: Draft;
	readonly setDraft: SetDraft;
	readonly isBusy: boolean;
	readonly calls: Calls;
	run(ask: () => Promise<Answer<"task">>): Promise<Answer<"task">>;
};

function Words({ task, draft, setDraft, isBusy, calls, run }: PartProps) {
	const { t } = useMessages(messages);
	const { id, version, status, statuses, pullRequest, conversation } = task;
	const changes = changesOf(draft, task);
	const isConflict = changes !== null && isOutdated(draft, task);
	const base = { title: task.title, text: task.text };
	const type = (typed: Pick<Draft, "title" | "text">) =>
		setDraft((last) => {
			const next = { ...last, ...typed, base: changes === null ? base : (last.base ?? base) };
			return isUntouched(next, task) ? withoutEdit(next) : next;
		});

	const save = async () => {
		const send = (now: string) => run(() => calls.save({ id, version: now, ...changes }));
		let answer = await send(version);
		// The service may only have moved the task on
		const newer = "error" in answer ? answer.task : undefined;
		if (newer !== undefined && !isOutdated({ ...draft, base }, newer)) answer = await send(newer.version);
		if ("ok" in answer) setDraft(withoutEdit);
	};

	return (
		<>
			<Field.Root>
				<Field.Label>{t("title")}</Field.Label>
				<Input value={draft.title ?? task.title} readOnly={isBusy} onValueChange={(title) => type({ title })} />
			</Field.Root>
			<div className={styles.facts}>
				<label className={styles.status}>
					{t("status")}
					<select
						value={status}
						disabled={isBusy}
						onChange={({ target }) => void run(() => calls.save({ id, version, status: target.value }))}
					>
						{statuses.map((name) => (
							<option key={name}>{name}</option>
						))}
					</select>
				</label>
				{pullRequest !== null && <NewTab href={pullRequest}>{t("pullRequest")}</NewTab>}
				{conversation !== null && <NewTab href={conversation}>{t("session")}</NewTab>}
			</div>
			<Field.Root>
				<Field.Label>{t("description")}</Field.Label>
				<TextArea
					className={styles.description}
					value={draft.text ?? task.text ?? ""}
					readOnly={isBusy || task.text === null}
					onValueChange={(text) => type({ text })}
				/>
			</Field.Root>
			{task.text === null && <Text className={styles.quiet}>{t("notEditable")}</Text>}
			{isConflict && (
				<section className={styles.conflict} aria-label={t("newVersion")}>
					<Text role="alert">{t("conflict")}</Text>
					<Text className={styles.quiet}>{t("newVersion")}</Text>
					<Text className={styles.words}>{`${task.title}\n\n${task.text ?? t("notEditable")}`}</Text>
					<div className={styles.facts}>
						<Button onClick={() => setDraft((last) => ({ ...last, base }))}>{t("useMine")}</Button>
						<Button hierarchy="secondary" onClick={() => setDraft(withoutEdit)}>
							{t("useNew")}
						</Button>
					</div>
				</section>
			)}
			<div>
				<Button disabled={changes === null || isConflict || isBusy} onClick={() => void save()}>
					{t("save")}
				</Button>
			</div>
		</>
	);
}

function NewTab({ href, children }: { readonly href: string; readonly children: string }) {
	return (
		<Link href={href} target="_blank" rel="noopener noreferrer">
			{children}
		</Link>
	);
}

function Messages({ task }: { readonly task: TaskDetail }) {
	const { t } = useMessages(messages);
	return (
		<section className={styles.messages} aria-label={t("messages")}>
			<Heading level={2} size={5}>
				{t("messages")}
			</Heading>
			{task.messages.length === 0 && <Text className={styles.quiet}>{t("noMessages")}</Text>}
			{task.messages.map((message) => (
				<MessageView key={message.id} message={message} />
			))}
		</section>
	);
}

function MessageView({ message: { author, writtenAt, parts } }: { readonly message: Message }) {
	const time = new Date(writtenAt).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
	return (
		<div className={styles.message}>
			<Text>
				<strong>{author}</strong> <span className={styles.quiet}>{time}</span>
			</Text>
			<Text className={styles.words}>
				{parts.map(({ text, link }, at) =>
					link === null ? (
						text
					) : (
						// biome-ignore lint/suspicious/noArrayIndexKey: a message's parts never change places
						<NewTab key={at} href={link}>
							{text}
						</NewTab>
					),
				)}
			</Text>
		</div>
	);
}

function ReplyBox({ task, draft, setDraft, isBusy, calls, run }: PartProps) {
	const { t } = useMessages(messages);
	const { isOpen, hint } = task.reply;
	const text = draft.reply ?? "";

	const send = async () => {
		// The same place for every try with the same words, so that the rules can tell whether an earlier one arrived
		const after = draft.after === undefined ? (task.messages.at(-1)?.id ?? null) : draft.after;
		setDraft((last) => ({ ...last, after }));
		const answer = await run(() => calls.reply({ id: task.id, text, after }));
		if ("ok" in answer) setDraft(withoutReply);
	};

	return (
		<>
			<Field.Root>
				<Field.Label>{t("reply")}</Field.Label>
				<TextArea
					value={text}
					disabled={!isOpen}
					readOnly={isBusy}
					onValueChange={(reply) => setDraft((last) => ({ ...withoutReply(last), reply }))}
				/>
			</Field.Root>
			<Text className={styles.quiet}>{hint}</Text>
			<div>
				<Button disabled={!isOpen || isBusy || text.trim() === ""} onClick={() => void send()}>
					{t("send")}
				</Button>
			</div>
		</>
	);
}
