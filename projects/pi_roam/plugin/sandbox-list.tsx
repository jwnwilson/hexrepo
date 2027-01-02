// The Sandboxes item's page: each sandbox, who uses it, and who waits for one. The owner can free one here.
import { Button } from "@earendil-works/elanor-react";
import { type Context, formatTime, idOf, PI_WORKSPACE, type WorkspaceId } from "@earendil-works/pi-roam/v1";
import {
	ConfirmPopover,
	type ThingViewProps,
	useLinks,
	useMessages,
	useThings,
	useWorkspace,
} from "@earendil-works/pi-roam/v1/web";
import { type ReactNode, useState } from "react";
import {
	BoardKind,
	type Freed,
	type Managed,
	type Pool,
	type PoolSettings,
	type Sandbox,
	type SandboxesKind,
	type SandboxSession,
	type Waiting,
	type WaitingTask,
} from "./contract.ts";
import { messages } from "./messages.ts";
import styles from "./sandbox-list.module.css";
import { isOff, MemoryUsed, PoolHeader, RestartButton } from "./sandbox-pool.tsx";

export const SANDBOXES_READ = ["sandboxes", "waiting", "pool", "restarting"] as const;
const INFO = ["info"] as const;
const WORDS = { free: "free", in_use: "inUse", cleaning: "cleaning", unreachable: "unreachable" } as const;
const PROBLEMS = { not_allowed: "freeNotAllowed", not_held: "freeNotHeld", not_stopped: "freeNotStopped" } as const;

/** What only the owner may do. The server checks it again. */
export type Manage = {
	readonly free: Free;
	readonly restart: (args: { readonly name: string }, ctx: Context) => Promise<Managed>;
	readonly configure: (settings: PoolSettings, ctx: Context) => Promise<Managed>;
};
type Free = (args: { readonly name: string; readonly session: WorkspaceId }, ctx: Context) => Promise<Freed>;

export function SandboxesPage({ held }: ThingViewProps<typeof SandboxesKind, typeof SANDBOXES_READ>) {
	const { sandboxes, waiting, pool, restarting } = held.data;
	const { manage } = held.can;
	return <SandboxList manage={manage} pool={pool} restarting={restarting} sandboxes={sandboxes} waiting={waiting} />;
}

type SandboxListProps = {
	readonly sandboxes: readonly Sandbox[];
	readonly waiting: Waiting;
	/** Nothing while the sandbox manager doesn't answer. */
	readonly pool: Pool | null;
	/** The names of those that restart now. */
	readonly restarting?: readonly string[];
	readonly manage?: Manage | undefined;
};

export function SandboxList({ sandboxes, waiting, pool, restarting = [], manage }: SandboxListProps) {
	const { t } = useMessages(messages);
	return (
		<div className={styles.page}>
			<PoolHeader configure={manage?.configure} pool={pool} sandboxes={sandboxes} />
			{sandboxes.length === 0 ? <p>{t("noSandboxes")}</p> : null}
			<ul aria-label={t("sandboxes")} className={styles.list}>
				{sandboxes.map((sandbox) => (
					<SandboxRow
						isRestarting={restarting.includes(sandbox.name)}
						key={sandbox.name}
						manage={manage}
						pool={pool}
						sandbox={sandbox}
					/>
				))}
			</ul>
			<WaitingList {...waiting} />
		</div>
	);
}

type SandboxRowProps = {
	readonly sandbox: Sandbox;
	readonly pool: Pool | null;
	readonly isRestarting: boolean;
	readonly manage: Manage | undefined;
};

function SandboxRow({ sandbox, pool, isRestarting, manage }: SandboxRowProps) {
	const { t } = useMessages(messages);
	const [problem, setProblem] = useState<(typeof PROBLEMS)[keyof typeof PROBLEMS]>();
	const { name, state, address, sessions } = sandbox;
	const free = manage?.free;
	const word = isOff(name, pool) ? "off" : isRestarting ? "restarting" : WORDS[state];
	const running = pool?.sandboxes.find((one) => one.name === name);
	const askToFree = async (session: WorkspaceId, ctx: Context) => {
		setProblem(undefined);
		const answer = await free?.({ name, session }, ctx);
		if (answer !== undefined && "error" in answer) setProblem(PROBLEMS[answer.error]);
	};
	return (
		<li className={styles.sandbox}>
			<div className={styles.row}>
				<strong>{name}</strong>
				<span>{t(word)}</span>
				<a href={address} rel="noreferrer" target="_blank">
					{t("previewOf", name)}
				</a>
				{manage && running ? <RestartButton name={name} restart={manage.restart} /> : null}
			</div>
			{running ? <MemoryUsed canManage={manage !== undefined} sandbox={running} /> : null}
			{sessions.map((session) => (
				<div className={styles.row} key={session.id}>
					<SessionLine session={session} />
					{free === undefined ? null : (
						<ConfirmPopover
							act={t("freeIt")}
							onConfirm={(ctx) => askToFree(session.id, ctx)}
							text={t("freeText")}
							title={t("freeTitle", name)}
							trigger={
								<Button aria-label={t("freeSandbox", name)} hierarchy="secondary" semantic="negative">
									{t("freeIt")}
								</Button>
							}
						/>
					)}
				</div>
			))}
			{state === "in_use" && sessions.length === 0 ? (
				// The owner sees every session, so there is none
				<span className={styles.about}>{t(free === undefined ? "usedByHidden" : "usedByArchived")}</span>
			) : null}
			{/* Always there, or a screen reader may miss the first message */}
			<output className={styles.problem}>{problem ? t(problem) : null}</output>
		</li>
	);
}

function SessionLine({ session }: { readonly session: SandboxSession }) {
	const { t } = useMessages(messages);
	const links = useLinks();
	const { id, name, project, by, isTask, since } = session;
	const starter = isTask ? t("notionTask") : by && t("startedBy", by);
	return (
		<Line about={[project && t("inProject", project), starter]} since={since}>
			<a href={links.href({ kind: "workspace", workspace: id })}>{name}</a>
		</Line>
	);
}

type LineProps = { readonly about: readonly string[]; readonly since: number; readonly children: ReactNode };

function Line({ about, since, children }: LineProps) {
	const { t } = useMessages(messages);
	const words = [...about, since > 0 ? t("since", timeText(since)) : ""].filter(Boolean);
	return (
		<span>
			{children} <span className={styles.about}>{words.join(" · ")}</span>
		</span>
	);
}

function timeText(at: number): string {
	const isToday = new Date(at).toDateString() === new Date().toDateString();
	const time = { hour: "2-digit", minute: "2-digit" } as const;
	return formatTime(at, isToday ? time : { ...time, day: "numeric", month: "short" });
}

function WaitingList({ tasks, sessions, others }: Waiting) {
	const { t } = useMessages(messages);
	const isEmpty = tasks.length + sessions.length + others === 0;
	return (
		<section>
			<h2 className={styles.heading}>{t("waitingForOne")}</h2>
			{isEmpty ? (
				<span className={styles.about}>{t("nobodyWaits")}</span>
			) : (
				<ul aria-label={t("waitingForOne")} className={styles.list}>
					{tasks.map((task) => (
						<li key={task.id}>
							<TaskLine task={task} />
						</li>
					))}
					{sessions.map((session) => (
						<li key={session.id}>
							<SessionLine session={session} />
						</li>
					))}
					{others > 0 ? <li className={styles.about}>{t("othersWait", others)}</li> : null}
				</ul>
			)}
		</section>
	);
}

/** Links to the task on the board, which is at the top. */
function TaskLine({ task: { id, name, since } }: { readonly task: WaitingTask }) {
	const { t } = useMessages(messages);
	const links = useLinks();
	const pi = useWorkspace(PI_WORKSPACE, INFO);
	const boards = useThings(PI_WORKSPACE, { kind: BoardKind });
	const workspace = pi.kind === "ready" ? pi.held.data.info.workspace : undefined;
	const thing = boards.kind === "ready" && boards.rows[0] ? idOf(BoardKind, boards.rows[0]) : undefined;
	const href =
		workspace && thing ? links.href({ kind: "thing", workspace, thing }, { kind: "piece", piece: [id] }) : undefined;
	return (
		<Line about={[t("notionTask")]} since={since}>
			{href === undefined ? name : <a href={href}>{name}</a>}
		</Line>
	);
}
