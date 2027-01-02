import assert from "node:assert/strict";
import { it } from "node:test";
import { REVIEW_TEXT } from "../review-section.ts";

it("tells agents where the review tools and the generator are", () => {
	for (const part of [
		"git diff --no-color origin/main...HEAD",
		"projects/pi_roam/widgets/code-review/build.py",
		"pi__html_widgets__widget__make",
		"pi__things__workspace__open",
	]) {
		assert.ok(REVIEW_TEXT.includes(part), part);
	}
});
