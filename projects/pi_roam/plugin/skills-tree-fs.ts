// The files of the skill folders the Skills page shows: what is listed, read, searched and saved under them. Plain Node
// files, given the roots, so the tests can run it in a temporary folder. Nothing here leaves the folders: a path whose
// real location is outside a root is refused, which also refuses a symbolic link that points out.

import { createHash } from "node:crypto";
import { type Dirent, promises as fs } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";

/** The most a file may hold to be read or saved here: a text, not a disk image. */
export const MAX_BYTES = 1024 * 1024;
/** Most entries a search looks at, so one big folder can't hold the server. */
const SEARCH_LIMIT = 5000;
/** Folders never searched or listed in search: they are not skills. */
const SKIPPED = new Set([".git", "node_modules"]);

export type SkillRoot = { readonly label: string; readonly path: string };
export type Entry = { readonly name: string; readonly path: string; readonly kind: "file" | "directory" };
export type Found = { readonly name: string; readonly path: string; readonly root: string };
export type Refusal = { readonly kind: "refused"; readonly message: string };

/** Where Pi reads skills on this machine: the home folder's two places. Their absence is not an error. */
export function homeSkillRoots(home: string = homedir()): SkillRoot[] {
	return [
		{ label: "~/.config/pi/skills", path: path.join(home, ".config", "pi", "skills") },
		{ label: "~/.agents/skills", path: path.join(home, ".agents", "skills") },
	];
}

/** The real path of `target` if it lies inside one of `roots` (or is one), else why not. */
export async function inside(roots: readonly SkillRoot[], target: string): Promise<string | Refusal> {
	const wanted = path.resolve(target);
	const real = await fs.realpath(wanted).catch(() => undefined);
	if (real === undefined) return { kind: "refused", message: "That file or folder doesn't exist." };
	for (const root of roots) {
		const rootReal = await fs.realpath(root.path).catch(() => undefined);
		if (rootReal === undefined) continue;
		if (real !== rootReal && !real.startsWith(rootReal + path.sep)) continue;
		// A repository's own files (its config, its history) are never shown or saved here
		if (path.relative(rootReal, real).split(path.sep).includes(".git")) {
			return { kind: "refused", message: "Git's own files aren't shown here." };
		}
		return real;
	}
	return { kind: "refused", message: "That is outside the skill folders." };
}

export function isRefusal(value: unknown): value is Refusal {
	return typeof value === "object" && value !== null && (value as Refusal).kind === "refused";
}

/** The sha-256 of a file's text, which a save must match to overwrite the file. */
export function hashOf(text: string): string {
	return createHash("sha256").update(text).digest("hex");
}

/** A root's entries, folders first, then by name. `path` is the folder to list, inside a root. */
export async function listFolder(roots: readonly SkillRoot[], folder: string): Promise<Entry[] | Refusal> {
	const real = await inside(roots, folder);
	if (isRefusal(real)) return real;
	const dirents = await fs.readdir(real, { withFileTypes: true }).catch(() => undefined);
	if (dirents === undefined) return { kind: "refused", message: "That folder can't be read." };
	return dirents
		.filter((entry) => !SKIPPED.has(entry.name))
		.map((entry) => toEntry(entry, real))
		.filter((entry): entry is Entry => entry !== undefined)
		.sort((a, b) => (a.kind === b.kind ? a.name.localeCompare(b.name) : a.kind === "directory" ? -1 : 1));
}

function toEntry(entry: Dirent, folder: string): Entry | undefined {
	if (entry.isDirectory()) return { name: entry.name, path: path.join(folder, entry.name), kind: "directory" };
	if (entry.isFile()) return { name: entry.name, path: path.join(folder, entry.name), kind: "file" };
	return undefined; // Symbolic links and other special files aren't listed
}

/** A file's text and its hash, if it is a text file inside a root and no bigger than `MAX_BYTES`. */
export async function readSkillFile(
	roots: readonly SkillRoot[],
	file: string,
): Promise<{ readonly text: string; readonly hash: string } | Refusal> {
	const real = await inside(roots, file);
	if (isRefusal(real)) return real;
	const stat = await fs.stat(real).catch(() => undefined);
	if (stat === undefined || !stat.isFile()) return { kind: "refused", message: "That is not a file." };
	if (stat.size > MAX_BYTES) return { kind: "refused", message: "That file is too big to edit here." };
	const buffer = await fs.readFile(real);
	if (buffer.includes(0)) return { kind: "refused", message: "That file is not text." };
	const text = buffer.toString("utf8");
	return { text, hash: hashOf(text) };
}

/**
 * Saves `text` over an existing file, but only if its hash is still `base`, the one the editor read. Else it refuses,
 * so a change made meanwhile (an agent's, say) is never overwritten by accident.
 */
export async function saveSkillFile(
	roots: readonly SkillRoot[],
	file: string,
	text: string,
	base: string,
): Promise<{ readonly hash: string } | Refusal | { readonly kind: "conflict"; readonly hash: string }> {
	if (Buffer.byteLength(text) > MAX_BYTES) return { kind: "refused", message: "That text is too big to save here." };
	const current = await readSkillFile(roots, file);
	if (isRefusal(current)) return current;
	if (current.hash !== base) return { kind: "conflict", hash: current.hash };
	const real = await inside(roots, file);
	if (isRefusal(real)) return real;
	await fs.writeFile(real, text, "utf8");
	return { hash: hashOf(text) };
}

/**
 * Files and folders whose name contains `query` (case-insensitive), up to `SEARCH_LIMIT` entries looked at, breadth
 * first, in each root. An empty query finds nothing.
 */
export async function findSkills(roots: readonly SkillRoot[], query: string): Promise<Found[]> {
	const wanted = query.trim().toLowerCase();
	if (wanted === "") return [];
	const found: Found[] = [];
	for (const root of roots) {
		const start = await fs.realpath(root.path).catch(() => undefined);
		if (start === undefined) continue;
		const queue = [start];
		let looked = 0;
		while (queue.length > 0 && looked < SEARCH_LIMIT) {
			const folder = queue.shift()!;
			const dirents = await fs.readdir(folder, { withFileTypes: true }).catch(() => []);
			for (const entry of dirents) {
				if (SKIPPED.has(entry.name)) continue;
				looked += 1;
				const full = path.join(folder, entry.name);
				if (entry.isDirectory()) queue.push(full);
				if (!entry.isFile() && !entry.isDirectory()) continue;
				if (entry.name.toLowerCase().includes(wanted))
					found.push({ name: entry.name, path: full, root: root.label });
				if (looked >= SEARCH_LIMIT) break;
			}
		}
	}
	return found;
}
