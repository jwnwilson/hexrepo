// Offers a skill's change as a pull request, when the skill lives in the configured repository's own checkout. Only
// that repository, only the one file, in a worktree of its own so the owner's checkout is left alone. The pull request
// is a draft: nobody merges it here.

import { execFile } from "node:child_process";
import { copyFile, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { hashOf, inside, isRefusal, type Refusal, type SkillRoot } from "./skills-tree-fs.ts";

/** The repository whose skills the page may propose changes to. */
export const CONFIGURED_REPO = "jwnwilson/hexrepo";
const BASE = "main";

/** Runs `git` or `gh` with arguments (never a shell) in `cwd`, and answers its output. */
export type Run = (command: string, args: readonly string[], cwd: string) => Promise<string>;

export const runProcess: Run = (command, args, cwd) =>
	new Promise((resolve, reject) => {
		execFile(command, [...args], { cwd, maxBuffer: 4 * 1024 * 1024 }, (error, stdout, stderr) => {
			if (error) reject(new Error(`${command} ${args[0] ?? ""} failed: ${stderr.trim() || error.message}`));
			else resolve(stdout.trim());
		});
	});

/** `owner/name` of a GitHub remote, whether https or ssh, with or without `.git`; else undefined. */
export function repoNameOf(url: string): string | undefined {
	const match =
		/^(?:https:\/\/github\.com\/|git@github\.com:|ssh:\/\/git@github\.com\/)([^/\s]+)\/([^/\s]+?)(?:\.git)?\/?$/i.exec(
			url.trim(),
		);
	return match ? `${match[1]}/${match[2]}`.toLowerCase() : undefined;
}

/** Whether the skill's checkout is the configured repository. Git failing says "none", never "yes". */
export async function configuredRepoOf(file: string, run: Run, repo = CONFIGURED_REPO): Promise<string | undefined> {
	try {
		const root = await run("git", ["rev-parse", "--show-toplevel"], path.dirname(file));
		// The configured URL itself: `get-url` shows it after any rewrite, so a test could not name the repository
		const url = await run("git", ["config", "--get", "remote.origin.url"], root);
		return repoNameOf(url) === repo.toLowerCase() ? root : undefined;
	} catch {
		return undefined;
	}
}

export type Proposed = { readonly kind: "opened"; readonly url: string };

/** The title and body a skill's pull request gets. */
export function proposalText(name: string): { title: string; body: string } {
	return {
		title: `Update skill ${name}`,
		body: `Proposes the change made to the skill \`${name}\` on Pi Roam's Skills page. Opened as a draft: review it before merging.`,
	};
}

/**
 * Opens a draft pull request for the saved skill file `file`: its change, committed alone on a new branch from the
 * current `origin/main`, pushed and opened with `gh`. Refused when the file isn't in a skill folder, isn't in the
 * configured repository's checkout, or has no change against `origin/main`.
 */
export async function proposeSkillChange(options: {
	readonly file: string;
	/** The hash of the text the page saved. The file on disk must still have it, or the pull request would carry text nobody saved here. */
	readonly saved: string;
	readonly roots: readonly SkillRoot[];
	readonly run: Run;
	readonly repo?: string;
	readonly now?: () => number;
}): Promise<Proposed | Refusal> {
	const { file, roots, run, now = Date.now } = options;
	const real = await inside(roots, file);
	if (isRefusal(real)) return real;
	const onDisk = await readFile(real, "utf8").catch(() => undefined);
	if (onDisk === undefined || hashOf(onDisk) !== options.saved) {
		return { kind: "refused", message: "The file changed since it was saved. Save it again first." };
	}
	const root = await configuredRepoOf(real, run, options.repo);
	if (root === undefined)
		return { kind: "refused", message: "This skill isn't in the configured repository's checkout." };
	const rel = path.relative(root, real);
	const { title, body } = proposalText(path.basename(path.dirname(real)));
	const branch = `skills/${path
		.basename(path.dirname(real))
		.replace(/[^a-z0-9-]/gi, "-")
		.toLowerCase()}-${now()}`;
	await run("git", ["fetch", "--quiet", "origin", BASE], root);
	const tmp = await mkdtemp(path.join(tmpdir(), "skill-pr-"));
	const worktree = path.join(tmp, "tree");
	// Only a branch this call makes is removed afterwards: an existing one with the name is left alone
	const existing = await run("git", ["branch", "--list", branch], root);
	if (existing !== "") {
		await rm(tmp, { recursive: true, force: true });
		return { kind: "refused", message: "A branch for this skill already exists. Try again in a moment." };
	}
	let made = false;
	try {
		await run("git", ["worktree", "add", "-b", branch, worktree, `origin/${BASE}`], root);
		made = true;
		const target = path.join(worktree, rel);
		await mkdir(path.dirname(target), { recursive: true });
		await copyFile(real, target);
		const diff = await run("git", ["status", "--porcelain", "--", rel], worktree);
		if (diff === "") return { kind: "refused", message: "This skill has no change against the main branch." };
		await run("git", ["add", "--", rel], worktree);
		await run("git", ["commit", "-m", title, "--", rel], worktree);
		await run("git", ["push", "--quiet", "-u", "origin", branch], worktree);
		const url = await run(
			"gh",
			["pr", "create", "--draft", "--base", BASE, "--head", branch, "--title", title, "--body", body],
			worktree,
		);
		return { kind: "opened", url };
	} finally {
		await run("git", ["worktree", "remove", "--force", worktree], root).catch(() => undefined);
		if (made) await run("git", ["branch", "-D", branch], root).catch(() => undefined);
		await rm(tmp, { recursive: true, force: true });
	}
}
