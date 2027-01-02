import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, it } from "node:test";
import {
	findSkills,
	hashOf,
	isRefusal,
	listFolder,
	MAX_BYTES,
	readSkillFile,
	type SkillRoot,
	saveSkillFile,
} from "../skills-tree-fs.ts";

let folders: string[] = [];
afterEach(() => {
	for (const folder of folders) rmSync(folder, { recursive: true, force: true });
	folders = [];
});

/** A home with one skills root holding `skill-a/SKILL.md`, and a file outside it. */
function fixture(): { root: SkillRoot; outside: string; skillFile: string } {
	const base = mkdtempSync(path.join(tmpdir(), "skills-tree-"));
	folders.push(base);
	const root = path.join(base, "skills");
	mkdirSync(path.join(root, "skill-a", "scripts"), { recursive: true });
	mkdirSync(path.join(root, ".git"));
	const skillFile = path.join(root, "skill-a", "SKILL.md");
	writeFileSync(skillFile, "---\nname: skill-a\ndescription: Does a thing\n---\nBody\n");
	writeFileSync(path.join(root, "skill-a", "scripts", "run.sh"), "echo hi\n");
	writeFileSync(path.join(root, "zz.md"), "# top\n");
	const outside = path.join(base, "secret.txt");
	writeFileSync(outside, "keep out\n");
	return { root: { label: "test", path: root }, outside, skillFile };
}

describe("listing", () => {
	it("lists folders first, then files by name, and skips .git", () => {
		const { root } = fixture();
		return listFolder([root], root.path).then((entries) => {
			assert.ok(!isRefusal(entries));
			assert.deepEqual(
				entries.map((entry) => `${entry.kind}:${entry.name}`),
				["directory:skill-a", "file:zz.md"],
			);
		});
	});

	it("refuses a folder outside the roots, and a symbolic link that points out", async () => {
		const { root, outside } = fixture();
		const link = path.join(root.path, "escape");
		symlinkSync(path.dirname(outside), link);
		assert.ok(isRefusal(await listFolder([root], path.dirname(outside))));
		assert.ok(isRefusal(await listFolder([root], link)));
		assert.deepEqual(await listFolder([root], link), {
			kind: "refused",
			message: "That is outside the skill folders.",
		});
	});

	it("doesn't list a symbolic link as an entry", async () => {
		const { root, outside } = fixture();
		symlinkSync(outside, path.join(root.path, "link.md"));
		const entries = await listFolder([root], root.path);
		assert.ok(!isRefusal(entries));
		assert.ok(!entries.some((entry) => entry.name === "link.md"));
	});
});

describe("reading and saving", () => {
	it("reads a text file with the hash a save needs", async () => {
		const { root, skillFile } = fixture();
		const read = await readSkillFile([root], skillFile);
		assert.ok(!isRefusal(read));
		assert.equal(read.hash, hashOf(read.text));
		assert.match(read.text, /Does a thing/);
	});

	it("refuses a file outside the roots and a file that isn't text", async () => {
		const { root, outside } = fixture();
		assert.ok(isRefusal(await readSkillFile([root], outside)));
		const binary = path.join(root.path, "image.bin");
		writeFileSync(binary, Buffer.from([0x89, 0x50, 0, 0x47]));
		assert.ok(isRefusal(await readSkillFile([root], binary)));
	});

	it("refuses a repository's own files, such as its config", async () => {
		const { root } = fixture();
		mkdirSync(path.join(root.path, ".git"), { recursive: true });
		const config = path.join(root.path, ".git", "config");
		writeFileSync(config, "[remote]\n url = secret\n");
		assert.ok(isRefusal(await readSkillFile([root], config)));
		assert.ok(isRefusal(await saveSkillFile([root], config, "x", hashOf("[remote]\n url = secret\n"))));
	});

	it("refuses a file bigger than the limit", async () => {
		const { root } = fixture();
		const big = path.join(root.path, "big.md");
		writeFileSync(big, Buffer.alloc(MAX_BYTES + 1, "a"));
		const read = await readSkillFile([root], big);
		assert.ok(isRefusal(read));
	});

	it("saves when the hash is the one the editor read", async () => {
		const { root, skillFile } = fixture();
		const read = await readSkillFile([root], skillFile);
		assert.ok(!isRefusal(read));
		const saved = await saveSkillFile([root], skillFile, "new text\n", read.hash);
		assert.ok(!isRefusal(saved) && !("kind" in saved));
		assert.equal(readFileSync(skillFile, "utf8"), "new text\n");
	});

	it("doesn't overwrite a file that changed since it was read", async () => {
		const { root, skillFile } = fixture();
		const read = await readSkillFile([root], skillFile);
		assert.ok(!isRefusal(read));
		writeFileSync(skillFile, "an agent changed this\n");
		const saved = await saveSkillFile([root], skillFile, "mine\n", read.hash);
		assert.ok(!isRefusal(saved) && "kind" in saved && saved.kind === "conflict");
		assert.equal(readFileSync(skillFile, "utf8"), "an agent changed this\n");
	});

	it("refuses to save outside the roots", async () => {
		const { root, outside } = fixture();
		const saved = await saveSkillFile([root], outside, "x", hashOf("keep out\n"));
		assert.ok(isRefusal(saved));
		assert.equal(readFileSync(outside, "utf8"), "keep out\n");
	});
});

describe("searching", () => {
	it("finds names that contain the query in any case, in nested folders", async () => {
		const { root } = fixture();
		const found = await findSkills([root], "RUN");
		assert.deepEqual(
			found.map((item) => item.name),
			["run.sh"],
		);
		assert.equal(found[0]?.root, "test");
	});

	it("finds nothing for an empty query", async () => {
		const { root } = fixture();
		assert.deepEqual(await findSkills([root], "  "), []);
	});
});
