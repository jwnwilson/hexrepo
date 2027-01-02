# Shared code review

A Pi Roam HTML widget for one immutable Git patch. Expand a file and click **+** beside a line, or open **File discussion**. Replies are visible to everyone with access to the widget. Comments are shared records, not direct messages or notifications.

## Create a review

From the repository under review, capture the intended range (replace `BASE` and `HEAD` with refs). Inspect the patch before sharing; it is visible to everyone with read access.

```sh
git -c core.quotePath=false diff --no-color --no-ext-diff --no-textconv BASE HEAD > /tmp/review.patch
python3 /path/to/hexrepo/projects/pi_roam/widgets/code-review/build.py < /tmp/review.patch > /tmp/review.html
```

In Pi Roam Code Mode, create and open the widget in the shared session:

```js
const path = '/tmp/review.html';
const lines = Number((await tools.bash({command:'wc -l < /tmp/review.html'})).output);
const pages = [];
for (let offset = 1; offset <= lines; offset += 6) {
  pages.push(await tools.read({path, offset, limit:6}));
}
const html = pages.join('\n');
const {widget} = await tools.pi__html_widgets__widget__make({name:'Code review', html});
await tools.pi__things__workspace__open({thing:widget});
```

For large generated files, read the HTML in chunks rather than passing truncated tool output. Use a separate widget for each revision; existing threads then remain attached to the exact code reviewed. This is a unified Git diff viewer, not a live working-tree monitor or combined merge-diff viewer.

## Participate as an agent

Read the widget HTML for its embedded `snapshot` (`id` and ordered `files`, each with `rows`). Read `pi__html_widgets__widget__state` for comments. A thread anchor is `fileIndex:rowIndex` (zero-based, counting hunk headers), or `fileIndex:file`. Post or reply using `pi__html_widgets__widget__change_state` with one operation:

```js
['s', ['comment:'+snapshot.id+':'+uniqueId], {anchor:'0:file', author:'Review agent', body:'...', at:Date.now()}]
```

Use a fresh ID per message so concurrent replies don't overwrite one another. Authors are display labels, not verified signatures. Widget state is capped at 1 MiB; start another review if it fills up. Share only with intended reviewers. Widget Read access permits commenting; reserve Write (which can replace the HTML) for maintainers.

Run the parser tests here with `python3 -m unittest`.
