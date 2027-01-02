// How many sandboxes there are, what they use, and the owner's buttons to restart and resize them.
import { Button, Modal } from "@earendil-works/elanor-react";
import type { Context } from "@earendil-works/pi-roam/v1";
import { ConfirmPopover, useAction, useMessages } from "@earendil-works/pi-roam/v1/web";
import { type FormEvent, useId, useState } from "react";
import type { Managed, Pool, PoolSandbox, PoolSettings, Sandbox } from "./contract.ts";
import { messages } from "./messages.ts";
import styles from "./sandbox-list.module.css";

const MB_PER_GB = 1024;
/** From these percentages on, the memory pie is yellow, then red. */
const YELLOW_FROM = 50;
const RED_FROM = 75;
/** What Docker and the publisher may use beside each sandbox's own memory. */
const BESIDE_GB = 2;
const PROBLEMS = {
	not_allowed: "manageNotAllowed",
	in_use: "manageInUse",
	unavailable: "manageUnavailable",
} as const;
/** The service checks them too, in `projects/pi_roam/manager`. */
const CHOICES = [
	{ name: "number", label: "howMany", from: 1, to: 5 },
	{ name: "memoryGb", label: "memoryEach", from: 2, to: 8 },
	{ name: "cpus", label: "cpusEach", from: 1, to: 6 },
] as const;

type Problem = (typeof PROBLEMS)[keyof typeof PROBLEMS];
type Configure = (settings: PoolSettings, ctx: Context) => Promise<Managed>;

/** Whether the owner chose a lower number, so that this one doesn't run. */
export function isOff(name: string, pool: Pool | null): boolean {
	return pool !== null && !pool.sandboxes.some((one) => one.name === name);
}

const numbersBetween = (from: number, to: number) =>
	Array.from({ length: to - from + 1 }, (_none, index) => from + index);

const inGb = (megabytes: number) => (megabytes / MB_PER_GB).toFixed(1);

type PoolHeaderProps = {
	readonly pool: Pool | null;
	readonly sandboxes: readonly Sandbox[];
	/** Only for the owner. */
	readonly configure: Configure | undefined;
};

export function PoolHeader({ pool, sandboxes, configure }: PoolHeaderProps) {
	const { t } = useMessages(messages);
	if (pool === null) return configure ? <p className={styles.about}>{t("noManager")}</p> : null;
	const { number, memoryGb, cpus } = pool.settings;
	const unknown = pool.sandboxes.filter(({ name }) => !sandboxes.some((one) => one.name === name));
	return (
		<div className={styles.header}>
			<div className={styles.row}>
				<span>
					{t("poolSummary", number)} <span className={styles.about}>{t("eachHas", memoryGb, cpus)}</span>
				</span>
				{configure ? <ChangeDialog configure={configure} pool={pool} /> : null}
			</div>
			{configure && unknown.length > 0 ? (
				<span className={styles.about}>{t("withoutMachine", unknown.map(({ name }) => name).join(", "))}</span>
			) : null}
		</div>
	);
}

function ChangeDialog({ pool, configure }: { readonly pool: Pool; readonly configure: Configure }) {
	const { t } = useMessages(messages);
	const [isOpen, setIsOpen] = useState(false);
	return (
		<Modal.Root onOpenChange={setIsOpen} open={isOpen}>
			<Modal.Trigger render={<Button hierarchy="secondary">{t("change")}</Button>} />
			<Modal.Portal>
				<Modal.Backdrop />
				<Modal.Viewport>
					<Modal.Popup>
						<Modal.Title>{t("changeSandboxes")}</Modal.Title>
						<Modal.Description>{t("changeText")}</Modal.Description>
						{/* New each time it opens, so it starts with what there is now */}
						<ChangeForm close={() => setIsOpen(false)} configure={configure} pool={pool} />
					</Modal.Popup>
				</Modal.Viewport>
			</Modal.Portal>
		</Modal.Root>
	);
}

type ChangeFormProps = { readonly pool: Pool; readonly configure: Configure; readonly close: () => void };

function ChangeForm({ pool, configure, close }: ChangeFormProps) {
	const { t } = useMessages(messages);
	const [settings, setSettings] = useState(pool.settings);
	const [problem, setProblem] = useState<Problem>();
	const needs = settings.number * (settings.memoryGb + BESIDE_GB) + pool.otherMemoryGb;
	const id = useId();
	const saving = useAction();
	const save = (event: FormEvent) => {
		event.preventDefault();
		setProblem(undefined);
		void saving.run(async (ctx) => {
			const answer = await configure(settings, ctx);
			if ("error" in answer) setProblem(PROBLEMS[answer.error]);
			else close();
		});
	};
	return (
		<form className={styles.form} onSubmit={save}>
			{CHOICES.map(({ name, label, from, to }) => (
				<div className={styles.choice} key={name}>
					<label htmlFor={`${id}-${name}`}>{t(label)}</label>
					<select
						className={styles.select}
						id={`${id}-${name}`}
						onChange={({ target }) => setSettings({ ...settings, [name]: Number(target.value) })}
						value={settings[name]}
					>
						{numbersBetween(from, to).map((one) => (
							<option key={one}>{one}</option>
						))}
					</select>
				</div>
			))}
			<output className={styles.warning}>
				{needs > pool.nodeMemoryGb ? t("mayRunOut", needs, pool.nodeMemoryGb) : null}
			</output>
			<output className={styles.problem}>{problem ? t(problem) : saving.error}</output>
			<div className={styles.actions}>
				<Modal.Close render={<Button hierarchy="secondary">{t("cancel")}</Button>} />
				<Button disabled={saving.pending} type="submit">
					{t("save")}
				</Button>
			</div>
		</form>
	);
}

/** What the sandbox uses now, and its containers, which have a limit of their own. */
export function MemoryUsed({ sandbox, canManage }: { readonly sandbox: PoolSandbox; readonly canManage: boolean }) {
	const { t } = useMessages(messages);
	const { memoryUsedMb: used, memoryGb: limit, dockerMemoryUsedMb: docker, isUpToDate } = sandbox;
	const percent = used === null || !limit ? null : Math.min(100, Math.round((used / (limit * MB_PER_GB)) * 100));
	const words = [
		used === null || limit === null || percent === null ? "" : t("memoryUsed", inGb(used), limit, percent),
		docker === null ? "" : t("dockerMemoryUsed", inGb(docker)),
		isUpToDate || !canManage ? "" : t("getsNewSize"),
	];
	return (
		<span className={styles.memory}>
			{percent === null ? null : <MemoryPie percent={percent} />}
			<span className={styles.about}>{words.filter(Boolean).join(" · ")}</span>
		</span>
	);
}

/** Hidden from screen readers, because the words beside it say the same. */
function MemoryPie({ percent }: { readonly percent: number }) {
	const level = percent < YELLOW_FROM ? "green" : percent < RED_FROM ? "yellow" : "red";
	return (
		<svg aria-hidden="true" className={styles.pie} data-level={level} viewBox="0 0 20 20">
			{/* A line as wide as the radius, so that its dash is a slice */}
			<circle className={styles.slice} cx="10" cy="10" pathLength="100" r="4.5" strokeDasharray={`${percent} 100`} />
			<circle className={styles.rim} cx="10" cy="10" r="9" />
		</svg>
	);
}

type RestartButtonProps = {
	readonly name: string;
	readonly restart: (args: { readonly name: string }, ctx: Context) => Promise<Managed>;
};

export function RestartButton({ name, restart }: RestartButtonProps) {
	const { t } = useMessages(messages);
	const [problem, setProblem] = useState<Problem>();
	const confirm = async (ctx: Context) => {
		setProblem(undefined);
		const answer = await restart({ name }, ctx);
		if ("error" in answer) setProblem(PROBLEMS[answer.error]);
	};
	return (
		<span className={styles.restart}>
			<output className={styles.problem}>{problem ? t(problem) : null}</output>
			<ConfirmPopover
				act={t("restart")}
				onConfirm={confirm}
				text={t("restartText")}
				title={t("restartTitle", name)}
				trigger={
					<Button aria-label={t("restartSandbox", name)} hierarchy="secondary">
						{t("restart")}
					</Button>
				}
			/>
		</span>
	);
}
