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

  const names = [...prose.children].map(({ tagName, className }) => `${tagName}${className && `.${className}`}`);
  assert.deepEqual(names, ["H3", "P", "UL", "OL", "DIV.wide", "PRE", "BLOCKQUOTE", "HR"]);
  assert.equal(prose.querySelector("p").innerHTML, "One<br>two &amp; <code>a &lt; b</code>");
  assert.deepEqual([...prose.querySelectorAll("li input")].map(({ checked, disabled }) => [checked, disabled]), [[true, true], [false, true]]);
  assert.equal(prose.querySelector("ol").start, 3);
  assert.equal(prose.querySelector("td strong").textContent, "2");
  assert.equal(prose.querySelector("pre").textContent, "a < b");
});

/** In the format of Notion's own reference. */
const outline = (node) => node.innerHTML.replaceAll(/ (?:class|target|rel)="[^"]*"/g, "");

for (const [text, html] of [
  ["Run <code>make a_b < *c*</code> now", "<p>Run <code>make a_b &lt; *c*</code> now</p>"],
  ["One<br />two<br>three", "<p>One<br>two<br>three</p>"],
  ['<span color="red">Red <u>and **bold**</u></span>', "<p>Red <u>and <strong>bold</strong></u></p>"],
  ["<b> a </b><i>b</i><s>c</s>", "<p><strong> a </strong><em>b</em><del>c</del></p>"],
  ["Before\n<h2 color=\"blue\">Plan</h2>\n<p />\nAfter", "<p>Before</p><h4>Plan</h4><p>After</p>"],
  ['<callout icon="💡" color="blue_bg">\nA **tip**\n\n- one\n</callout>', "<div><span>💡</span><div><p>A <strong>tip</strong></p><ul><li>one</li></ul></div></div>"],
  ['<toggle heading="h2">\nMore\n\n<toggle>\nDeep\n\n`</toggle>`\n</toggle>\n</toggle>', "<details><summary>More</summary><div><details><summary>Deep</summary><div><p><code>&lt;/toggle&gt;</code></p></div></details></div></details>"],
  ['<ol type="a">\n<li color="red">\nx\n</li>\n</ol>', '<ol type="a"><li><p>x</p></li></ol>'],
  ['<columns><column ratio="50">\nA\n</column><column>\nB\n</column></columns>', "<div><div><p>A</p></div><div><p>B</p></div></div>"],
  ['<table header-row="true">\n<tr>\n<td>Case</td>\n</tr>\n<tr color="red">\n<td><code>x</code></td>\n</tr>\n</table>', '<div tabindex="0"><table><thead><tr><th>Case</th></tr></thead><tbody><tr><td><code>x</code></td></tr></tbody></table></div>'],
  ['<mention url="user://1">Sam</mention>, <mention url="https://www.notion.so/a">Plan</mention>', '<p>Sam, <a href="https://www.notion.so/a">Plan</a></p>'],
  ['<file source="javascript:alert(1)">Notes</file>', "<p>Notes</p>"],
  ["<table>\n<tr>\n<td>Use `` `</td>` ``</td>\n<td />\n<td><code></tr></code></td>\n<td>open\n</tr>\n</table>", '<div tabindex="0"><table><tbody><tr><td>Use <code>`&lt;/td&gt;`</code></td><td></td><td><code>&lt;/tr&gt;</code></td><td>open</td></tr></tbody></table></div>'],
  ["<callout>\nuse \\</callout> here\n</callout>", "<div><div><p>use &lt;/callout&gt; here</p></div></div>"],
  ["<toggle>\n<p />\n\nx\n</toggle>", "<details><summary></summary><div><p>x</p></div></details>"],
  ['<mention url="user://1">__init__ &amp; co</mention>', "<p>__init__ &amp; co</p>"],
  ["```\n<callout>\n```", '<pre tabindex="0"><code>&lt;callout&gt;</code></pre>'],
  ["Use <address> and <code>, or \\<br>", "<p>Use &lt;address&gt; and &lt;code&gt;, or &lt;br&gt;</p>"],
]) {
  test(`draws Notion's ${JSON.stringify(text).slice(0, 60)}`, async () => {
    assert.equal(outline(await drawn(text)), html);
  });
}

test("draws Notion's dates", async () => {
  const prose = await drawn('<date start="2027-01-15" end="2027-01-16" end-time="09:30" />');
  assert.match(prose.textContent, /15.* to .*16.* 09:30/);
});

for (const text of ["<callout>".repeat(8_000), "<code>".repeat(8_000), '<b x="'.repeat(8_000), "<b>".repeat(30_000) + "</b>", "<callout>\n".repeat(10_000) + "</callout>", "<h1>x\n<h2>y\n<toggle>\n".repeat(2_000)]) {
  test(`odd tags don't hold up the page: ${JSON.stringify(text.slice(0, 12))}`, async () => {
    const from = performance.now();
    await drawn(text);
    assert.ok(performance.now() - from < 2_000);
  });
}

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
  '<image source="javascript:alert(1)">x</image>',
  '<span onclick="alert(1)">x</span>',
  '<mention url="javascript:alert(1)">x</mention>',
  '<callout icon="<img src=x onerror=alert(1)>">x</callout>',
  '[x](https://example.com/"onmouseover="alert(1))',
]) {
  test(`never runs or loads ${text}`, async () => {
    const prose = await drawn(text);

    assert.deepEqual([...prose.querySelectorAll("img, script, b")], []);
    for (const link of prose.querySelectorAll("a")) assert.match(link.href, /^https?:/);
    for (const node of prose.querySelectorAll("*")) {
      assert.deepEqual(node.getAttributeNames().filter((name) => name.startsWith("on")), []);
    }
    assert.notEqual(prose.textContent.trim(), "");
  });
}

for (const host of ["openhands.test", "a.openhands.test"]) {
  test(`loads no picture from ${host}, where the owner is signed in`, async () => {
    const prose = await drawn(`![x](https://${host}/oauth2/sign_out)`);

    assert.equal(prose.querySelector("img"), null);
    assert.equal(prose.querySelector("a").textContent, "x");
    const tag = await drawn(`<image source="https://${host}/oauth2/sign_out">x</image>`);
    assert.equal(tag.querySelector("img"), null);
  });
}

test("a text that can't be drawn shows as it was typed", async (context) => {
  context.mock.method(console, "warn", () => {});
  const prose = await drawn(">".repeat(45_000));

  assert.equal(prose.textContent.length, 45_000);
  assert.ok(world.field("Reply"));
});
