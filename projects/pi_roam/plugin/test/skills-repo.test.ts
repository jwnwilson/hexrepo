import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, it } from "node:test";
import { configuredRepoOf, proposeSkillChange, type Run, repoNameOf, runProcess } from "../skills-repo.ts";
import { hashOf, isRefusal, type SkillRoot } from "../skills-tree-fs.ts";

let folders: string[] = [];
/** Every call to `gh` answers this; the real one opens pull requests on GitHub, so tests never run it. */
const FAKE_PR = "https://github.com/jwnwilson/hexrepo/pull/999";
const guarded: Run = async (command, args, cwd) => {
	if (command === "gh") return FAKE_PR;
	return runProcess(command, args, cwd);
};
afterEach(() => {
	for (const folder of folders) rmSync(folder, { recursive: true, force: true });
	folders = [];
});

const git = (cwd: string, ...args: string[]) => execFileSync("git", args, { cwd, stdio: "pipe" }).toString().trim();

/** A bare "origin" and a checkout of it with a skill on main, plus a fake `gh` that records what it was asked. */
function fixture(remote = "https://github.com/jwnwilson/hexrepo.git") {
	const base = mkdtempSync(path.join(tmpdir(), "skills-repo-"));
	folders.push(base);
	const bare = path.join(base, "origin.git");
	const checkout = path.join(base, "hexrepo");
	git(base, "init", "-q", "--bare", "-b", "main", bare);
	git(base, "init", "-q", "-b", "main", checkout);
	git(checkout, "config", "user.email", "agent@example.com");
	git(checkout, "config", "user.name", "Agent");
	mkdirSync(path.join(checkout, ".agents", "skills", "deploy"), { recursive: true });
	writeFileSync(
		path.join(checkout, ".agents", "skills", "deploy", "SKILL.md"),
		"---\nname: deploy\ndescription: d\n---\nold\n",
	);
	git(checkout, "add", "-A");
	git(checkout, "commit", "-q", "-m", "init");
	git(checkout, "remote", "add", "origin", remote);
	git(checkout, "config", `url.${bare}.insteadOf`, remote);
	git(checkout, "push", "-q", "origin", "main");
	// The configured URL is GitHub's, but pushes and fetches go to the local bare repository, so nothing reaches GitHub
	git(checkout, "config", `url.${bare}.insteadOf`, remote);
	const root: SkillRoot = { label: "repo", path: path.join(checkout, ".agents", "skills") };
	const file = path.join(root.path, "deploy", "SKILL.md");
	return { bare, checkout, root, file };
}

describe("which repository", () => {
	it("reads the owner and name of a GitHub remote in each form", () => {
		assert.equal(repoNameOf("https://github.com/JWNWilson/hexrepo.git"), "jwnwilson/hexrepo");
		assert.equal(repoNameOf("git@github.com:jwnwilson/hexrepo"), "jwnwilson/hexrepo");
		assert.equal(repoNameOf("https://example.com/jwnwilson/hexrepo"), undefined);
	});

	it("finds the checkout only when its origin is the configured repository", async () => {
		const { checkout, file } = fixture();
		assert.equal(await configuredRepoOf(file, runProcess), checkout);
		assert.equal(await configuredRepoOf(file, runProcess, "someone/else"), undefined);
	});

	it("answers none for a folder that isn't a checkout, rather than failing", async () => {
		const folder = mkdtempSync(path.join(tmpdir(), "not-git-"));
		folders.push(folder);
		writeFileSync(path.join(folder, "SKILL.md"), "x");
		assert.equal(await configuredRepoOf(path.join(folder, "SKILL.md"), runProcess), undefined);
	});
});

describe("proposing a change", () => {
	it("pushes only the skill's change on a new branch and opens a draft pull request", async () => {
		const { bare, root, file, checkout } = fixture();
		writeFileSync(file, "---\nname: deploy\ndescription: d\n---\nnew\n");
		const calls: string[][] = [];
		const run: Run = async (command, args, cwd) => {
			calls.push([command, ...args]);
			return guarded(command, args, cwd);
		};
		const result = await proposeSkillChange({
			file,
			roots: [root],
			run,
			now: () => 42,
			saved: hashOf(readFileSync(file, "utf8")),
		});
		assert.deepEqual(result, { kind: "opened", url: FAKE_PR });
		const pr = calls.find((call) => call[0] === "gh");
		assert.ok(pr?.includes("--draft"));
		assert.ok(pr?.includes("skills/deploy-42"));
		const pushed = git(bare, "show", "skills/deploy-42:.agents/skills/deploy/SKILL.md");
		assert.match(pushed, /new/);
		assert.equal(git(bare, "rev-list", "--count", "main"), "1");
		assert.equal(git(checkout, "branch", "--list", "skills/deploy-42"), "");
		assert.equal(readFileSync(file, "utf8").includes("new"), true, "the owner's working copy keeps its change");
	});

	it("refuses a file outside the configured repository, and opens nothing", async () => {
		const { root, file, bare } = fixture("https://github.com/someone/else.git");
		writeFileSync(file, "changed\n");
		const calls: string[] = [];
		const run: Run = async (command, args, cwd) => {
			calls.push(`${command} ${args[0] ?? ""}`);
			return runProcess(command, args, cwd);
		};
		const result = await proposeSkillChange({
			file,
			roots: [root],
			run,
			now: () => 1,
			saved: hashOf(readFileSync(file, "utf8")),
		});
		assert.ok(isRefusal(result));
		assert.ok(!calls.includes("gh "));
		assert.ok(!calls.includes("git push"));
		assert.equal(git(bare, "branch", "--list", "skills/*"), "");
	});

	it("refuses a file changed after it was saved, so the pull request carries only saved text", async () => {
		const { root, file, bare } = fixture();
		writeFileSync(file, "---\nname: deploy\ndescription: d\n---\nsaved\n");
		const saved = hashOf(readFileSync(file, "utf8"));
		writeFileSync(file, "saved\nedited outside Pi Roam\n");
		const calls: string[] = [];
		const run: Run = async (command, args, cwd) => {
			calls.push(`${command} ${args[0] ?? ""}`);
			return guarded(command, args, cwd);
		};
		const result = await proposeSkillChange({ file, roots: [root], run, now: () => 5, saved });
		assert.ok(isRefusal(result));
		assert.ok(!calls.includes("git push"));
		assert.equal(git(bare, "branch", "--list", "skills/*"), "");
	});

	it("refuses when the skill has no change against main", async () => {
		const { root, file, bare } = fixture();
		const result = await proposeSkillChange({
			file,
			roots: [root],
			run: guarded,
			now: () => 2,
			saved: hashOf(readFileSync(file, "utf8")),
		});
		assert.ok(isRefusal(result));
		assert.equal(git(bare, "branch", "--list", "skills/*"), "");
	});
});
