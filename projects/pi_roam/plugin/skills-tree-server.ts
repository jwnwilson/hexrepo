// The Skills page's server side: the methods of `SkillTree`, over the skill folders of this machine (`skills-tree-fs.ts`).
// Each call reads the folders again, so what an agent changed a moment ago is what the page shows.

import { configuredRepoOf, proposeSkillChange, runProcess } from "./skills-repo.ts";
import {
	findSkills,
	homeSkillRoots,
	inside,
	isRefusal,
	listFolder,
	readSkillFile,
	saveSkillFile,
} from "./skills-tree-fs.ts";

/** The methods the page calls, each answering the contract's shape. */
export const skillTreeMethods = {
	roots: async () => ({ roots: homeSkillRoots() }),
	list: async ({ path }: { readonly path: string }) => {
		const entries = await listFolder(homeSkillRoots(), path);
		return isRefusal(entries) ? entries : { kind: "listed" as const, entries };
	},
	read: async ({ path }: { readonly path: string }) => {
		const read = await readSkillFile(homeSkillRoots(), path);
		return isRefusal(read) ? read : { kind: "text" as const, text: read.text, hash: read.hash };
	},
	save: async ({ path, text, base }: { readonly path: string; readonly text: string; readonly base: string }) => {
		const saved = await saveSkillFile(homeSkillRoots(), path, text, base);
		if (isRefusal(saved)) return saved;
		return "kind" in saved
			? { kind: "conflict" as const, hash: saved.hash }
			: { kind: "saved" as const, hash: saved.hash };
	},
	find: async ({ query }: { readonly query: string }) => ({ found: await findSkills(homeSkillRoots(), query) }),
	repo: async ({ path }: { readonly path: string }) => {
		// Only a skill file's own checkout counts: a path outside the skill folders answers no
		const real = await inside(homeSkillRoots(), path);
		if (isRefusal(real)) return { configured: false };
		return { configured: (await configuredRepoOf(real, runProcess)) !== undefined };
	},
	propose: async ({ path, saved }: { readonly path: string; readonly saved: string }) => {
		const proposed = await proposeSkillChange({ file: path, saved, roots: homeSkillRoots(), run: runProcess });
		return proposed.kind === "opened" ? { kind: "opened" as const, url: proposed.url } : proposed;
	},
};
