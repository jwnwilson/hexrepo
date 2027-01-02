// The Skills page: the skill folders of this machine as a tree that expands like VS Code's, a search, and a text editor
// for the file picked. Only Pi Roam's owner sees it (`SkillTree` admits the owner alone).
import { Button } from "@earendil-works/elanor-react";
import {
	ChevronRightIcon,
	DescriptionIcon,
	ExpandMoreIcon,
	FolderIcon,
	FolderOpenIcon,
	type Held,
	NotAvailable,
	SearchIcon,
	type ThingViewProps,
	useAction,
	useHeld,
	useMessages,
} from "@earendil-works/pi-roam/v1/web";
import { useCallback, useEffect, useState } from "react";
import { type SkillEntryRow, type SkillFound, type SkillRootRow, type SkillsKind, SkillTree } from "./contract.ts";
import { messages } from "./messages.ts";
import styles from "./skills-page.module.css";

const NOTHING = [] as const;

/** The file being edited: what was read, and the draft in the editor. */
type Open = {
	readonly path: string;
	readonly name: string;
	readonly base: string;
	readonly draft: string;
	/** Whether the draft has changed since it was read or saved. */
	readonly changed: boolean;
	/** Whether this skill is in the configured repository's checkout, so its change can be offered as a pull request. */
	readonly configured: boolean;
	/** The pull request opened for the saved text, if any. */
	readonly proposed?: string;
	readonly notice: "none" | "saved" | "conflict" | "refused" | "failed";
	readonly message?: string;
};

export function SkillsPage({ workspace: _workspace }: ThingViewProps<typeof SkillsKind>) {
	const hold = useHeld(SkillTree, {}, NOTHING);
	if (hold.kind === "loading") return null;
	if (hold.kind !== "ready") return <NotAvailable />;
	return <Skills held={hold.held} />;
}

function Skills({ held }: { readonly held: Held<typeof SkillTree> }) {
	const { t } = useMessages(messages);
	const { overlap } = useAction(held);
	const [roots, setRoots] = useState<readonly SkillRootRow[] | undefined>(undefined);
	const [query, setQuery] = useState("");
	const [found, setFound] = useState<readonly SkillFound[] | undefined>(undefined);
	const [open, setOpen] = useState<Open | undefined>(undefined);

	useEffect(() => {
		void overlap((ctx) => held.plain.roots({}, ctx)).then((result) => {
			if (result.kind === "done") setRoots(result.value.roots);
			else setRoots([]);
		});
	}, [held, overlap]);

	useEffect(() => {
		const wanted = query.trim();
		if (wanted === "") {
			setFound(undefined);
			return;
		}
		const timer = setTimeout(() => {
			void overlap((ctx) => held.plain.find({ query: wanted }, ctx)).then((result) => {
				if (result.kind === "done") setFound(result.value.found);
			});
		}, 200);
		return () => clearTimeout(timer);
	}, [query, held, overlap]);

	const pick = useCallback(
		async (path: string, name: string) => {
			const result = await overlap((ctx) => held.plain.read({ path }, ctx));
			if (result.kind !== "done") {
				setOpen({
					path,
					name,
					base: "",
					draft: "",
					changed: false,
					configured: false,
					notice: "failed",
					message: t("readFailed"),
				});
				return;
			}
			const read = result.value;
			if (read.kind === "refused") {
				setOpen({
					path,
					name,
					base: "",
					draft: "",
					changed: false,
					configured: false,
					notice: "refused",
					message: read.message,
				});
				return;
			}
			const repo = await overlap((ctx) => held.plain.repo({ path }, ctx));
			const configured = repo.kind === "done" && repo.value.configured;
			setOpen({ path, name, base: read.hash, draft: read.text, changed: false, configured, notice: "none" });
		},
		[held, overlap, t],
	);

	const propose = useCallback(async () => {
		if (open === undefined) return;
		const result = await overlap((ctx) => held.plain.propose({ path: open.path, saved: open.base }, ctx));
		if (result.kind !== "done") setOpen({ ...open, message: t("prFailed") });
		else if (result.value.kind === "opened") setOpen({ ...open, proposed: result.value.url, message: undefined });
		else setOpen({ ...open, message: result.value.message });
	}, [held, open, overlap, t]);

	const save = useCallback(async () => {
		if (open === undefined) return;
		const result = await overlap((ctx) =>
			held.plain.save({ path: open.path, text: open.draft, base: open.base }, ctx),
		);
		if (result.kind !== "done") {
			setOpen({ ...open, notice: "failed", message: t("saveFailed") });
			return;
		}
		const saved = result.value;
		if (saved.kind === "saved") setOpen({ ...open, base: saved.hash, changed: false, notice: "saved" });
		else if (saved.kind === "conflict") setOpen({ ...open, notice: "conflict", message: t("conflict") });
		else setOpen({ ...open, notice: "refused", message: saved.message });
	}, [held, open, overlap, t]);

	return (
		<div className={styles.page}>
			<div className={styles.tree}>
				<label className={styles.search}>
					<SearchIcon />
					<input
						aria-label={t("search")}
						className={styles.input}
						onChange={(event) => setQuery(event.target.value)}
						placeholder={t("search")}
						value={query}
					/>
				</label>
				{found !== undefined ? (
					<FoundList found={found} onPick={pick} />
				) : roots === undefined ? (
					<p className={styles.muted}>{t("loading")}</p>
				) : roots.length === 0 ? (
					<p className={styles.muted}>{t("noRoots")}</p>
				) : (
					<ul className={styles.list} aria-label={t("skillsTitle")}>
						{roots.map((root) => (
							<FolderNode
								depth={0}
								entry={{ name: root.label, path: root.path, kind: "directory" }}
								held={held}
								key={root.path}
								onPick={pick}
								selected={open?.path}
							/>
						))}
					</ul>
				)}
			</div>
			<Editor
				open={open}
				onChange={(draft) => setOpen(open && { ...open, draft, changed: true, notice: "none" })}
				onPropose={propose}
				onSave={save}
			/>
		</div>
	);
}

type NodeProps = {
	readonly entry: SkillEntryRow;
	readonly depth: number;
	readonly held: Held<typeof SkillTree>;
	readonly selected: string | undefined;
	readonly onPick: (path: string, name: string) => void;
};

/** A folder that expands in place, or a file that opens in the editor. Children load when a folder first opens. */
function FolderNode({ entry, depth, held, selected, onPick }: NodeProps) {
	const { t } = useMessages(messages);
	const { overlap } = useAction(held);
	const [expanded, setExpanded] = useState(false);
	const [children, setChildren] = useState<readonly SkillEntryRow[] | undefined>(undefined);
	const [failed, setFailed] = useState<string | undefined>(undefined);
	const isFolder = entry.kind === "directory";

	const toggle = useCallback(async () => {
		const next = !expanded;
		setExpanded(next);
		if (!next || children !== undefined) return;
		const result = await overlap((ctx) => held.plain.list({ path: entry.path }, ctx));
		if (result.kind !== "done") setFailed(t("readFailed"));
		else if (result.value.kind === "refused") setFailed(result.value.message);
		else setChildren(result.value.entries);
	}, [children, entry.path, expanded, held, overlap, t]);

	const activate = () => (isFolder ? void toggle() : onPick(entry.path, entry.name));
	const Icon = isFolder ? (expanded ? FolderOpenIcon : FolderIcon) : DescriptionIcon;
	return (
		<li>
			<div
				aria-expanded={isFolder ? expanded : undefined}
				aria-selected={selected === entry.path}
				className={styles.row}
				data-selected={selected === entry.path || undefined}
				onClick={activate}
				onKeyDown={(event) => {
					if (event.key === "Enter" || event.key === " ") {
						event.preventDefault();
						activate();
					}
				}}
				role="treeitem"
				style={{ paddingInlineStart: 8 + depth * 14 }}
				tabIndex={0}
			>
				<span className={styles.chevron} aria-hidden="true">
					{isFolder ? expanded ? <ExpandMoreIcon /> : <ChevronRightIcon /> : null}
				</span>
				<Icon />
				<span className={styles.name}>{entry.name}</span>
			</div>
			{isFolder && expanded ? (
				<ul className={styles.list}>
					{children === undefined && failed === undefined ? (
						<li className={styles.muted} style={{ paddingInlineStart: 8 + (depth + 1) * 14 }}>
							{t("loading")}
						</li>
					) : null}
					{failed !== undefined ? (
						<li className={styles.muted} style={{ paddingInlineStart: 8 + (depth + 1) * 14 }}>
							{failed}
						</li>
					) : null}
					{(children ?? []).map((child) => (
						<FolderNode
							depth={depth + 1}
							entry={child}
							held={held}
							key={child.path}
							onPick={onPick}
							selected={selected}
						/>
					))}
				</ul>
			) : null}
		</li>
	);
}

function FoundList({
	found,
	onPick,
}: {
	readonly found: readonly SkillFound[];
	readonly onPick: (path: string, name: string) => void;
}) {
	const { t } = useMessages(messages);
	if (found.length === 0) return <p className={styles.muted}>{t("nothingFound")}</p>;
	return (
		<ul className={styles.list} aria-label={t("search")}>
			{found.map((item) => (
				<li key={item.path}>
					<button className={styles.found} onClick={() => onPick(item.path, item.name)} type="button">
						<span className={styles.name}>{item.name}</span>
						<span className={styles.muted}>{item.path}</span>
					</button>
				</li>
			))}
		</ul>
	);
}

function Editor({
	open,
	onChange,
	onSave,
	onPropose,
}: {
	readonly open: Open | undefined;
	readonly onChange: (draft: string) => void;
	readonly onSave: () => void;
	readonly onPropose: () => void;
}) {
	const { t } = useMessages(messages);
	if (open === undefined) return <p className={styles.muted}>{t("pickFile")}</p>;
	const editable = open.notice !== "refused" && open.notice !== "failed";
	return (
		<section className={styles.editor} aria-label={open.name}>
			<header className={styles.head}>
				<span className={styles.name}>{open.name}</span>
				<span className={styles.muted}>{open.path}</span>
				<span className={styles.muted}>
					{open.notice === "saved" && !open.changed ? t("saved") : open.changed ? t("unsaved") : ""}
				</span>
				<Button disabled={!editable || !open.changed} onClick={onSave} type="button">
					{t("save")}
				</Button>
				{open.configured && open.notice === "saved" && !open.changed && open.proposed === undefined ? (
					<Button onClick={onPropose} type="button">
						{t("openPr")}
					</Button>
				) : null}
			</header>
			{open.proposed !== undefined ? (
				<p className={styles.notice}>
					{t("prOpened")}{" "}
					<a href={open.proposed} rel="noreferrer" target="_blank">
						{open.proposed}
					</a>
				</p>
			) : null}
			{open.message !== undefined ? <p className={styles.notice}>{open.message}</p> : null}
			{editable ? (
				<textarea
					aria-label={open.name}
					className={styles.code}
					onChange={(event) => onChange(event.target.value)}
					spellCheck={false}
					value={open.draft}
				/>
			) : null}
		</section>
	);
}
