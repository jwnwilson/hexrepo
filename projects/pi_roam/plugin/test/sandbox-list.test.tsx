import assert from "node:assert/strict";
import { it } from "node:test";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import type { Freed, Sandbox, SandboxSession } from "../contract.ts";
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
const USED: Sandbox = { name: "sandbox-0", state: "in_use", address: ADDRESS, sessions: [SESSION] };

it("shows a session's name as text, and links to the preview", async () => {
	const page = await componentPage({ as: "owner" });
	const name = '<img src="x" onerror="alert(1)">';

	page.render(<SandboxList sandboxes={[{ ...USED, sessions: [{ ...SESSION, name }] }]} waiting={NOBODY} />);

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
	page.render(<SandboxList free={free} sandboxes={[USED]} waiting={NOBODY} />);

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

	page.render(<SandboxList sandboxes={[]} waiting={waiting} />);

	const list = await page.screen.findByRole("list", { name: "Waiting for a sandbox" });
	assert.deepEqual(
		[...list.children].map(({ textContent }) => textContent),
		["HEX-2 - Add a shop Notion task", "Try a map in aipet · started by Sam", "2 more that you can't see"],
	);
});
