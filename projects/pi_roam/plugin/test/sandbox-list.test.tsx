import assert from "node:assert/strict";
import { it } from "node:test";
import type { WorkspaceId } from "@earendil-works/pi-roam/v1";
import { componentPage } from "@earendil-works/pi-roam/v1/testing/component";
import { SandboxList } from "../sandbox-list.tsx";

it("shows a session's name as text, and links to the preview", async () => {
	const page = await componentPage({ as: "owner" });
	const name = '<img src="x" onerror="alert(1)">';
	const address = "https://sandbox-pi-1.example.com";
	const sessions = [{ id: "s1" as WorkspaceId, name }];

	page.render(<SandboxList sandboxes={[{ name: "sandbox-0", state: "in_use", address, sessions }]} />);

	assert.ok(await page.screen.findByText("In use"));
	assert.ok(await page.screen.findByText(name));
	assert.equal(document.querySelector("img[src=x]"), null);
	const link = await page.screen.findByRole("link", { name: "Preview of sandbox-0" });
	assert.deepEqual(
		["href", "target", "rel"].map((one) => link.getAttribute(one)),
		[address, "_blank", "noreferrer"],
	);
});
