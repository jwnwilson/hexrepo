import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import { TASK, settle, start } from "./helpers.js";

let world;
beforeEach(() => {
  world = start();
});
afterEach(() => world.stop());

/** The description as the page draws it. Agents and Notion write it, so nothing in it can be trusted. */
async function drawn(text) {
  world.answers.read = { ok: { ...TASK, text } };
  await world.open("t1");
  await settle();
  return world.find(".description .written");
}

test("draws what people write in tasks", async () => {
  const prose = await drawn(
    ["# Plan", "One\ntwo &amp; `a < b`", "- [x] done\n- [ ] ~~later~~", "3. third", "| A | B |\n|---|---|\n| 1 | **2** |", "```js\na < b\n```", "> quote", "---"].join("\n\n"),
  );

  const names = [...written.children].map(({ tagName, className }) => `${tagName}${className && `.${className}`}`);
  assert.deepEqual(names, ["H3", "P", "UL", "OL", "DIV.wide", "PRE", "BLOCKQUOTE", "HR"]);
  assert.equal(prose.querySelector("p").innerHTML, "One<br>two &amp; <code>a &lt; b</code>");
  assert.deepEqual([...written.querySelectorAll("li input")].map(({ checked, disabled }) => [checked, disabled]), [[true, true], [false, true]]);
  assert.equal(prose.querySelector("ol").start, 3);
  assert.equal(prose.querySelector("td strong").textContent, "2");
  assert.equal(prose.querySelector("pre").textContent, "a < b");
});

test("shows a picture, or its name if it can't", async () => {
  const prose = await drawn("![A plan](https://example.com/a.png)");
  const image = prose.querySelector("a > img");
  assert.deepEqual([image.alt, image.src, image.referrerPolicy], ["A plan", "https://example.com/a.png", "no-referrer"]);

  image.dispatchEvent(new world.window.Event("error"));
  assert.match(prose.querySelector("a").textContent, /A plan \(the image can't be shown here\)/);
});

for (const text of [
  "<img src=x onerror=alert(1)>",
  "a <b onclick=alert(1)>b</b>",
  "<script>alert(1)</script>",
  "[click](javascript:alert(1))",
  "[click](data:text/html,hi)",
  "![x](javascript:alert(1))",
  "![x](http://home.example/pixel.png)",
  "<javascript:alert(1)>",
  '[x](https://example.com/"onmouseover="alert(1))',
]) {
  test(`never runs or loads ${text}`, async () => {
    const prose = await drawn(text);

    assert.deepEqual([...written.querySelectorAll("img, script, b")], []);
    for (const link of prose.querySelectorAll("a")) assert.match(link.href, /^https?:/);
    for (const node of prose.querySelectorAll("*")) {
      assert.deepEqual(node.getAttributeNames().filter((name) => name.startsWith("on")), []);
    }
    assert.notEqual(prose.textContent.trim(), "");
  });
}
