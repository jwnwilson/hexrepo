import assert from "node:assert/strict";
import { it } from "node:test";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import type { Freed, Managed, Pool, Sandbox, SandboxSession } from "../contract.ts";
import { SandboxList } from "../sandbox-list.tsx";

const NOBODY = { tasks: [], sessions: [], others: 0 };
const ADDRESS = "https://sandbox-pi-1.example.com";
const SESSION: SandboxSession = {
	id: "s1" as WorkspaceId,
	name: "Try a map",
	project: "aipet",
	by: "Sam",
	isTask: false,
	since: 0,
};
const unexpected = async (): Promise<never> => assert.fail("Nobody pressed this");
const NOTHING_ELSE = { free: unexpected, restart: unexpected, configure: unexpected };
const POOL: Pool = {
	settings: { number: 2, memoryGb: 4, cpus: 4 },
	nodeMemoryGb: 15.6,
	otherMemoryGb: 3.5,
	sandboxes: [
		{ name: "sandbox-0", isReady: true, isUpToDate: false, memoryGb: 6, memoryUsedMb: 1229, dockerMemoryUsedMb: 50 },
		{ name: "sandbox-1", isReady: true, isUpToDate: true, memoryGb: 4, memoryUsedMb: null, dockerMemoryUsedMb: null },
	],
};
const USED: Sandbox = { name: "sandbox-0", state: "in_use", address: ADDRESS, sessions: [SESSION] };

it("shows a session's name as text, and links to the preview", async () => {
	const page = await componentPage({ as: "owner" });
	const name = '<img src="x" onerror="alert(1)">';

	page.render(
		<SandboxList sandboxes={[{ ...USED, sessions: [{ ...SESSION, name }] }]} pool={null} waiting={NOBODY} />,
	);

	assert.ok(await page.screen.findByText("In use"));
	assert.ok(await page.screen.findByText(name));
	assert.ok(await page.screen.findByText("in aipet · started by Sam"));
	assert.equal(document.querySelector("img[src=x]"), null);
	const link = await page.screen.findByRole("link", { name: "Preview of sandbox-0" });
	assert.deepEqual(
		["href", "target", "rel"].map((one) => link.getAttribute(one)),
		[ADDRESS, "_blank", "noreferrer"],
	);
	// Nobody else is offered it
	assert.equal(page.screen.queryByRole("button", { name: "Free sandbox-0" }), null);
});

it("asks before it frees a sandbox, and says why it couldn't", async () => {
	const page = await componentPage({ as: "owner" });
	const asked: unknown[] = [];
	const free = async (args: unknown): Promise<Freed> => {
		asked.push(args);
		return { error: "not_stopped" };
	};
	page.render(<SandboxList manage={{ ...NOTHING_ELSE, free }} sandboxes={[USED]} pool={null} waiting={NOBODY} />);

	(await page.screen.findByRole("button", { name: "Free sandbox-0" })).click();
	const act = await page.screen.findByRole("button", { name: "Free it" });
	assert.deepEqual(asked, []);
	act.click();

	assert.ok(await page.screen.findByText(/couldn't be stopped/));
	assert.deepEqual(asked, [{ name: "sandbox-0", session: "s1" }]);
});

it("shows who waits", async () => {
	const page = await componentPage({ as: "owner" });
	const waiting = { tasks: [{ id: "p1", name: "HEX-2 - Add a shop", since: 0 }], sessions: [SESSION], others: 2 };

	page.render(<SandboxList sandboxes={[]} pool={null} waiting={waiting} />);

	const list = await page.screen.findByRole("list", { name: "Waiting for a sandbox" });
	assert.deepEqual(
		[...list.children].map(({ textContent }) => textContent),
		["HEX-2 - Add a shop Notion task", "Try a map in aipet · started by Sam", "2 more that you can't see"],
	);
});

it("says so when nobody waits", async () => {
	const page = await componentPage({ as: "owner" });

	page.render(<SandboxList sandboxes={[USED]} pool={null} waiting={NOBODY} />);

	assert.ok(await page.screen.findByRole("heading", { name: "Waiting for a sandbox" }));
	assert.ok(page.screen.getByText("Nobody is waiting."));
	assert.equal(page.screen.queryByRole("list", { name: "Waiting for a sandbox" }), null);
});

it("shows what each sandbox uses, and which are off", async () => {
	const page = await componentPage({ as: "owner" });
	const off: Sandbox = { ...USED, name: "sandbox-2", state: "unreachable", sessions: [] };

	page.render(<SandboxList pool={POOL} sandboxes={[USED, off]} waiting={NOBODY} />);

	// Its own limit, because it still has the old one
	assert.ok(await page.screen.findByText("Memory 1.2 of 6 GB (20%) · Docker 0.0 GB"));
	assert.ok(await page.screen.findByText("Off"));
	assert.ok(await page.screen.findByText("4 GB, 4 CPUs each"));
	// Friends only look
	assert.deepEqual(page.screen.queryAllByRole("button"), []);
	assert.equal(page.screen.queryByText(/Not in Pi Roam yet/), null);
});

it("colours the memory pie by how full it is", async () => {
	const page = await componentPage({ as: "owner" });
	// Of 4 GB: 49%, 50%, 74%, 75%, more than all of it, and not known
	const used = [2007, 2048, 3031, 3072, 5000, null];
	const one = POOL.sandboxes[1]!;
	const pool = { ...POOL, sandboxes: used.map((mb, n) => ({ ...one, name: `sandbox-${n}`, memoryUsedMb: mb })) };
	const sandboxes = pool.sandboxes.map(({ name }) => ({ ...USED, name, sessions: [] }));

	page.render(<SandboxList pool={pool} sandboxes={sandboxes} waiting={NOBODY} />);

	const list = await page.screen.findByRole("list", { name: "Sandboxes" });
	const pies = [...list.children].map((row) => {
		const pie = row.querySelector("svg[data-level]");
		return pie && [pie.getAttribute("data-level"), pie.querySelector("circle")?.getAttribute("stroke-dasharray")];
	});
	assert.deepEqual(pies, [
		["green", "49 100"],
		["yellow", "50 100"],
		["yellow", "74 100"],
		["red", "75 100"],
		["red", "100 100"],
		null,
	]);
});

it("says that a sandbox restarts, whatever else is known of it", async () => {
	const page = await componentPage({ as: "owner" });
	const cleaning: Sandbox = { ...USED, name: "sandbox-1", state: "cleaning", sessions: [] };
	const off: Sandbox = { ...USED, name: "sandbox-2", state: "cleaning", sessions: [] };
	const shown = {
		pool: POOL,
		sandboxes: [{ ...USED, state: "unreachable" } as const, cleaning, off],
		waiting: NOBODY,
	};

	page.render(<SandboxList {...shown} restarting={["sandbox-0", "sandbox-2"]} />);

	const list = await page.screen.findByRole("list", { name: "Sandboxes" });
	const words = [...list.children].map((row) => row.querySelector("span")?.textContent);
	assert.deepEqual(words, ["Restarting", "Cleaning", "Off"]);
});

it("asks before it restarts a sandbox, and says why it couldn't", async () => {
	const page = await componentPage({ as: "owner" });
	const asked: unknown[] = [];
	const restart = async (args: unknown): Promise<Managed> => {
		asked.push(args);
		return { error: "unavailable" };
	};
	page.render(<SandboxList manage={{ ...NOTHING_ELSE, restart }} pool={POOL} sandboxes={[USED]} waiting={NOBODY} />);

	(await page.screen.findByRole("button", { name: "Restart sandbox-0" })).click();
	const act = await page.screen.findByRole("button", { name: "Restart" });
	assert.deepEqual(asked, []);
	act.click();

	assert.ok(await page.screen.findByText(/didn't work/));
	assert.deepEqual(asked, [{ name: "sandbox-0" }]);
	assert.ok(page.screen.getByText(/Not in Pi Roam yet: sandbox-1\./));
});

it("changes the number and size, and warns when they may need more than there is", async () => {
	const page = await componentPage({ as: "owner" });
	const asked: unknown[] = [];
	let answer: Managed = { error: "in_use" };
	const configure = async (settings: unknown): Promise<Managed> => {
		asked.push(settings);
		return answer;
	};
	page.render(<SandboxList manage={{ ...NOTHING_ELSE, configure }} pool={POOL} sandboxes={[USED]} waiting={NOBODY} />);
	(await page.screen.findByRole("button", { name: "Change" })).click();
	const choose = async (label: string, value: string) => {
		const select = await page.screen.findByRole<HTMLSelectElement>("combobox", { name: label });
		select.value = value;
		select.dispatchEvent(new Event("change", { bubbles: true }));
	};

	assert.equal(page.screen.queryByText(/may use/), null);
	await choose("Sandboxes", "3");
	assert.ok(await page.screen.findByText(/may use 21.5 GB, and the computer has 15.6 GB/));
	await choose("Memory each (GB)", "2");
	await choose("CPUs each", "1");
	const save = page.screen.getByRole("button", { name: "Save" });
	save.click();

	assert.ok(await page.screen.findByText(/Free it first/));
	assert.deepEqual(asked, [{ number: 3, memoryGb: 2, cpus: 1 }]);
	answer = { ok: true };
	save.click();
	// The page is hidden from the accessibility tree until the dialog has closed
	await page.screen.findByRole("button", { name: "Change" });
	assert.equal(asked.length, 2);
});
