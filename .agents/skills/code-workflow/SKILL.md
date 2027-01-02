---
name: code-workflow
description: Use when making any code change in hexrepo that ends in a pull request - a feature, bug fix, refactor or task from a board - including when the code is already written, the tests pass, or the owner wants the pull request quickly.
---

# Code workflow

The owner reviews the pull request, not the code as you write it. Everything here exists so that review is quick and finds nothing you could have found.

Do the five steps in order. Fix what you find without asking, unless the fix changes what the owner asked for. Steps 2 to 4 also apply when the work was finished before you read this.

## 1. Build it and open a draft (and mark it ready when complete)

1. Read the `hexrepo-architecture` skill to see where the code goes, and decide the layer of each part before you write it. For `openhands`, `pi_roam` or the cluster, read their skill too.
2. Branch from an updated `origin/main`. Use a separate worktree if other work is in the checkout.
3. Write a failing test, then the code. Run the project's tests and lint.
4. Commit only when both pass. Push, then `gh pr create --draft`. When the work is complete (see step 4 below), `gh pr ready` it.
5. **Add the pull request to its task**, if there is one, so the owner finds it even if you stop with a question. Tasks that OpenHands or Pi Roam gave you, on a branch `agent/notion-...`, get the link by themselves: open the pull request from that branch and from no other. For any other task on a board that you can edit, put the link in its **Pull request** field yourself. If you can't, give the owner the link and say that the task doesn't have it.

If the owner said not to push, do steps 2 to 4 and stop there.

**If the owner drops the task,** stop here. Stop what you started for it, and leave the code as it is: don't undo it or push an empty change. On a task that OpenHands or Pi Roam gave you, say what you cleaned up and end your message with `<!-- task: closed -->` on a line of its own. The task is then set to Closed and its pull request is closed, without any rights of yours. For other work, close the pull request with `gh pr close`, and set the task to **Closed** if you can edit it. Never do either unless the owner asks.

## 2. Cut the tests down

Read every test you added or changed. Keep a test only if you can name the bug it would catch that no other test does.

- **Merge** cases that differ only in values into one parametrized test.
- **Delete** tests of the framework, of mocks, of constants, or of behaviour another test already covers. In FastAPI projects, `test_crud_endpoints.py` already covers CRUD routes.
- **Keep** the new behaviour, its edge cases, and anything about permissions, money or lost data.
- **Leave** tests you didn't write, unless your change made them redundant.

Run the tests again. Each project still needs its minimum coverage.

## 3. Review your own diff

Read `git diff origin/main...HEAD` from top to bottom as if someone else wrote it, and check a to c below. Then, unless the diff changes only documentation, **have one fresh agent try to break it**, because it hasn't seen your reasons. This is the owner's own request for an agent, on every code change, even a small one:

- **Claude Code:** the `Agent` tool, with `subagent_type: "general-purpose"`.
- **Pi Roam**, in code mode: `await tools.pi__subagents__tools__spawn({ name: "reviewer", task, context: "fresh", wait: true })`. Its answer is in `text`.
- **Neither works:** do the same task yourself, and say so in the pull request.

Give it this task, with the gaps filled in, and wait for its answer:

> Break the change in `git diff origin/main...HEAD`, in `<folder>`. It should <what the owner asked for>. Read AGENTS.md first, and keep its rules. Look past the diff too: who calls this, and every setup and first run that the README describes. Prove each finding by running the real code, with stand-ins for anything live. Work in a temporary copy, and don't change this folder, push or post anything. For each finding, give the command, its output, and what it should have done. Leave out what you didn't run, and matters of style. Finding nothing is a fine answer.

Run each finding's command yourself. Drop the ones that don't fail, and rate the rest in b.

**a. Architecture.** Check the diff against `hexrepo-architecture`: right folder, right layer (rules in `domain`, nothing there that reaches a network, file or setting), no duplicate of a library, version raised for a changed library, CI lists updated for a new project.

**b. Risk.** List what could go wrong and rate each one:

| Rating | Means | Do |
|---|---|---|
| High | Lost or exposed data, broken login, an outage, a migration that can't be undone | Fix now, with a test |
| Medium | Wrong result in a realistic case, a documented setup that stops working, an unhandled failure, a breaking API change | Fix now, with a test |
| Low | Unlikely and harmless, or a matter of style | Mention it in the pull request |

Always consider: input checks, who may call it, secrets in code or logs, old clients, retries and running twice, and undoing the deploy. If the diff changes a secret or setting, check that whatever is already running picks it up: most services read them only when they start, so the deploy must restart them, including when it is run again after failing halfway. For every command whose result decides what happens next, ask what happens if it fails rather than answers: a lookup or safety check that can't run must stop the script, not count as "none found" or "safe". `|| true`, `!` and an empty result all hide that.

**c. Database.** If the diff touches a query, model or migration, count the queries and read the plan. Don't judge by eye.

- Queries don't grow with the number of rows. Watch for a repository call or lazy relationship inside a loop. Load them together: `selectinload` or `joined` in SQLAlchemy (`joined` needs `unique_query = True` on the repository), `select_related` or `prefetch_related` in Django.
- Lists have a limit. `CrudRouter` returns every row unless `page_size` is sent.
- Columns you filter, join or sort by have an index. Django indexes foreign keys, but SQLAlchemy and Postgres don't. `__like` filters can't use a normal index.
- Run `EXPLAIN ANALYZE` on new queries, with a few thousand rows.
- Migrations don't lock a big table: add a column as nullable, fill it in batches, and build indexes on live tables with `CREATE INDEX CONCURRENTLY` (in Django, `AddIndexConcurrently` with `atomic = False`). Upgrade and downgrade both work.

Go round again after fixing, until a full pass finds nothing High or Medium.

## 4. Run it

Passing tests don't count as running it. Start the app and use the change the way a person would, including one failure case.

**Never use `make run`, `db`, `test` or `down` in `aipet_be`, `fastapi_admin`, `job_finder_9000` or `libs/task`.** They delete every Docker container on the computer. Use these, from the project's folder, after `uv sync --all-extras --all-groups` in a backend:

| Project | Start it |
|---|---|
| `aipet_be` | `docker compose -p mytask up -d db redis`, `PYTHONPATH=src uv run manage.py migrate`, `PYTHONPATH=src uv run manage.py runserver 8000`. Try `/api/v1/health` and `/api/v1/docs` |
| `fastapi_admin` | `docker compose -p mytask up -d db`, `env $(cat env/local.env \| xargs) uv run alembic upgrade head` (in bash), `PYTHONPATH=src ENVIRONMENT=dev uv run uvicorn app.interactor.api.fastapi.main:app --port 8000 --env-file env/local.env`. Routes that need a login answer 403: try those with the `client` test fixture |
| `aipet_fe` | `pnpm install --frozen-lockfile`, `pnpm exec vite --port 8088 --strictPort --open=false`. It calls the backend on port 8000. Set `VITE_DISABLE_AUTH=false` for the login pages or any call that needs a user, and log in as one you made with `manage.py createsuperuser` |
| `aipet` | `make install`, copy `apps/server/.env.example` to `apps/server/.env`, then `pnpm dev`. Client on port 8080, server on 3000 |
| `llm_training_service` | `uv sync --extra dev --extra inference --extra training`, then `uv run pytest tests/unit tests/integration`. In `ui`: `npm ci`, `npm test -- --run`, `npm run dev`. Don't run the smoke or e2e tests: they rent GPUs |
| `monitor` | A Lambda with no server. Call its handler with a sample event |
| `openhands`, `pi_roam` | See the `openhands` skill. Don't deploy to test |

If an app's port is taken, use another one. The Compose files fix the database's port and container name, so if those are taken, use a temporary copy of the file with both changed, and point `DB_URL` at it. Don't stop what is using them. Before you migrate, wait for Postgres: `docker compose -p mytask exec -T db timeout 60 sh -c 'until pg_isready -q -h 127.0.0.1; do sleep 1; done'`. If it fails, read `docker compose -p mytask logs db`. When you finish, stop what you started, unless a sandbox uses it: `docker compose -p mytask down -v`.

### If anything on screen changed

Check it in a real browser, then record it. Install the tools once, outside the repo:

```bash
npm --prefix ~/.cache/pr-media install playwright ffmpeg-static
(cd ~/.cache/pr-media && npx playwright install chromium)
```

Write the steps a reviewer would follow, in a temporary folder:

```js
// /tmp/pr/steps.mjs
export default async (page, shot) => {
  await page.selectOption("#mood", "happy");
  await page.getByText("Bunny").waitFor(); // fails if the change doesn't work
  await shot("filtered");
};
```

```bash
S=.agents/skills/code-workflow/scripts
node $S/record.mjs http://localhost:8088 /tmp/pr/after /tmp/pr/steps.mjs     # demo.gif, final.png, filtered.png
```

For the "before" picture, run `origin/main` in another worktree on another port, and take the same page:

```bash
node $S/record.mjs http://localhost:8089 /tmp/pr/before --no-gif            # final.png
```

The script fails on page errors and broken steps. **Open every image and look at it**: a blank page is also a picture. Check a phone width too if the layout changed.

No screen? Save the real request and response, or the command and its output, before and after.

### Start a sandbox

**Only when the task or the owner asks for one**, or when you work inside a Pi Roam sandbox, where people follow the preview live. Otherwise skip this part: the images, or the saved requests and output, are enough. In a sandbox, the owner tries the change before merging. It works where `SANDBOX_URLS` is set, in OpenHands on the home cluster and in a Pi Roam sandbox. The address needs a login.

| | OpenHands | Pi Roam sandbox |
|---|---|---|
| Addresses | Three. A new sandbox replaces the oldest | One. A new preview replaces the last |
| While you work | A dev server, if it helps | A dev server from the start of the job. Post the address in the session |
| Link in the pull request | A finished build | The same address, from the dev server |
| Push and pull request | `git push`, `gh` | `open-pr`: see [its instructions](../../../projects/pi_roam/image/sandbox/AGENTS.md) |

Build the frontend so that it calls its own address, then start it. For `aipet_fe`:

```bash
VITE_API_BASE_URL=/api/v1 npx pnpm@10 build
node ../../$S/sandbox.mjs start "$(git branch --show-current)" --dir dist --api 8200   # prints the address
```

- `--api` is the backend's port. Leave it out if the change doesn't need one. Without a frontend, use only `--api`.
- Ports 8000 and 8001 belong to OpenHands there. Run the backend on 8200 or above, start it with `setsid nohup ... &`, and leave it and its database running for the sandbox.
- For the login pages of `aipet_fe`, or anything that needs a user, also set `VITE_DISABLE_AUTH=false` in the build. Otherwise the sandbox skips them. Then give the owner an account, because signing up needs an email that is never sent. See below.
- You can't open the address yourself: the network rules block it, and it needs the owner's login. Open the port that the script prints instead, such as `http://localhost:8101`, and use the change there.
- Run it again after every push that changes the app. The address stays the same.
- After a restart, previews start again, a build from the same folder, so keep the `dist` folder. Backends and their databases don't come back.

**To show your work while you do it,** add the app's dev server instead of a build. It reloads when you save, and its log is in `$SANDBOX_STATE`. This works for `aipet_fe` and `aipet`. For `aipet_fe`:

```bash
node ../../$S/sandbox.mjs start "$(git branch --show-current)" --live "VITE_API_BASE_URL=/api/v1 npx pnpm@10 dev" --port 8088 --api 8200
```

For `aipet`, from `projects/aipet`, start the game server, then the client:

```bash
npx pnpm@10 install --frozen-lockfile
setsid nohup npx pnpm@10 --filter server dev > /tmp/aipet-server.log 2>&1 &
node ../../$S/sandbox.mjs start "$(git branch --show-current)" --live "VITE_SERVER_URL=/game npx pnpm@10 --filter client exec webpack serve --config webpack.dev.js" --port 8080 --route /game=3000
```

The game server must be on port 3000, because it calls itself there. Start it once, as it reloads by itself. If one from another branch has that port, your preview would show that one without a warning: stop it first, if you started it. Don't use the client's `pnpm dev` here, as it adds `--open`. Behind the sandbox the game starts at its login screen: choose **Quick Play**. A build can't reach the game server, so leave `aipet`'s sandbox live.

In OpenHands, before you mark the pull request ready, start `aipet_fe` again from a build, so that what the link shows stops changing while you do something else.

If it fails or says there is no hosting here, write why in the pull request. Never use a public tunnel instead.

**Test account.** All sandboxes share one, saved outside the repo. After migrating `aipet_be`, add it to the new database, from that project's folder:

```bash
F=$SANDBOX_STATE/test-login
[ -s $F ] || (umask 077; echo "sandbox@example.com $(openssl rand -hex 12)" > $F)
read -r U P < $F
DJANGO_SUPERUSER_USERNAME=$U DJANGO_SUPERUSER_EMAIL=$U DJANGO_SUPERUSER_PASSWORD=$P PYTHONPATH=src uv run manage.py createsuperuser --noinput
```

"That username is already taken" means the account is already there. Sign in with it yourself first. In the pull request, put only the command that shows it to the owner, never the password. For OpenHands:

```bash
kubectl exec -n openhands canvas-0 -c canvas -- cat /home/openhands/.openhands/sandboxes/test-login
```

For Pi Roam, with your sandbox's name from `$HOSTNAME`:

```bash
kubectl exec -n pi-roam sandbox-0 -c sandbox -- cat /home/pi/.local/state/previews/test-login
```

## 5. Finish the pull request

Upload the images. They go on the `pr-media` branch, because GitHub has no command for attaching them:

```bash
cp /tmp/pr/before/final.png /tmp/pr/before.png; cp /tmp/pr/after/final.png /tmp/pr/after.png
bash $S/publish-media.sh /tmp/pr/before.png /tmp/pr/after.png /tmp/pr/after/demo.gif   # prints the Markdown
```

**The repo is public, and so is every image at once.** Use made-up data, and check for keys, email addresses and private addresses first.

Push, then set the description with `gh pr edit --body-file`. Fill in every section. If one doesn't apply, write why:

```markdown
## What changed
<two or three plain sentences: what is different for the user, and why>

## Try it
<the sandbox's address, what to click or call there, and the command that shows the test account if the app has its own login> or "No sandbox: not asked for", or why it couldn't be started

## See it
<demo.gif>

| Before | After |
|---|---|
| <before.png> | <after.png> |

## How to review
<which files to read, in what order, and the one decision most worth checking>

## Checks
- Tests: <command and result>. Removed or merged: <which, and why>
- Ran locally: <what you did and saw, including the failure case>
- Architecture: <anything moved or changed to fit>
- Fresh reviewer: <each finding that held, with its command and output> or "Found nothing", "Documentation only" or "No tool for it"
- Risks fixed: <High and Medium ones>. Left: <Low ones>
- Database: <queries counted, plan, indexes, migration> or "Not touched"

## Not checked
<what you couldn't verify, and how the owner can>

## After merging
<deploys, settings or migrations the owner must run> or "Nothing"
```

### Monitor until the current commit is ready to merge

Opening the PR, updating its body, pushing a fix, or seeing one green check is **not** the end of the task.

1. **Read it back.** Run `gh pr view <PR> --json body,headRefOid,isDraft,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup,url`. Compare the published body with the file you submitted and the head SHA with `git rev-parse HEAD`. If an edit failed, correct it and read it back. Don't assume that a successful push updated the description.
2. **Watch checks and reviews together.** Use `gh pr checks <PR> --watch --interval 30` for CI. Also inspect PR conversation comments, submitted reviews and **all pages** of review threads (including unresolved inline threads, via GitHub's `pullRequest.reviewThreads` GraphQL connection). Repeat while checks or requested bot reviews are pending, and once again after they settle. No checks yet, a failed lookup, `UNKNOWN` mergeability or a stale SHA is not green. A skipped deployment on a PR is expected; a missing applicable test is not.
3. **Fix proactively.** Read failed logs (`gh run view <run> --log-failed`), reproduce the problem, make the smallest in-scope fix, rerun the affected tests, push, and update the PR's evidence. Address valid review findings; reply on the thread with the fix/commit or a concrete reason not to change it. Don't dismiss reviews, resolve someone else's objection without agreement, or weaken checks to turn them green. Fix conflicts without dropping others' changes. For transient failures, verify the cause before retrying. After every push or new review, repeat from step 1 for the **new head**. If a dependency was rerun, rerun the evidence gate too.
4. **Always mark it ready once the work is complete.** As soon as the code, the tests, the evidence and the PR body are done, run `gh pr ready <PR>`, even when checks are still pending or a human approval is still needed. Draft means only "still in progress by me". Leave it draft only while you are still fixing your own work, and say so in the PR. Then verify with `gh pr view <PR> --json isDraft` that it reads `false`; a PR left in draft counts as not finished. Ready-for-review is not the same as ready-to-merge: keep monitoring checks and reviews after marking ready.
5. **Finish only on verified evidence.** Recheck the SHA, applicable checks, review decision, unresolved threads and merge state immediately before reporting. The PR must be open, non-draft, green, conflict-free, with required reviews satisfied and no outstanding actionable feedback. Report the link and verified commit. **Never merge, enable auto-merge, approve your own PR or bypass protection.** The existing rule about explicit owner instructions to merge still applies.

If progress really needs a person (required approval, missing rights, a scope decision, or an unavailable service), say **blocked**: link the PR, give the failing check or review and the exact next action. The PR stays ready (it is complete and waiting), and the blocker goes in the PR and in your report. Use the existing task follow-up below or an authorized wake-up if the wait outlasts the session. Don't silently abandon pending CI, spin indefinitely on a human approval, or post duplicate reminders. Stop if the owner cancels the task.

### What CI enforces

For PRs into `main`, **PR evidence and applicable CI** checks the seven nonempty body sections, visible review media for likely UI paths (or `Media exception: <specific reason>` under **See it**), and successful applicable PR workflows for the current head. Treat a UI change as a UI change even if its path isn't detected. A media exception explains a gap; it does not mark an unperformed required check done. People still judge whether the evidence demonstrates the change.

**Admin setup after merging:** require `PR evidence and applicable CI` (GitHub Actions) in the `main` branch ruleset or protection settings, alongside existing required checks; keep the branch up to date before merge. Do not replace existing protections. Without the required-check setting, CI reports failure but cannot prevent a merge.

### Tell the task's owner

A task's **Owner** in Notion reviews it and answers questions. If it is empty, that is the repository's owner.

- **Tasks that OpenHands or Pi Roam gave you:** end your turn with what you need from them. The server comments that on the task and, in Pi Roam, puts it in their inbox. Don't send a second message.
- **Scheduled checks:** if nobody answers, the server wakes you after 1, 3 and 7 days. Fix what you can without them, such as conflicts and failed checks. Otherwise change nothing, and say again what you need. Your answer is their reminder, so it must make sense by itself.
- **Another session in Pi Roam, for a task on a board that you can read:** when the pull request is ready, or you are stuck, ask its owner with `pi__things__workspace__ask`. Put the task, the link and what you need in `question`, and the owner in `to`, if they are in the session. If nobody has answered when you next work on it, ask once more, not each time.

## When you want to skip a step

| Thought | Instead |
|---|---|
| "It's late and they want it soon" | A pull request the owner has to test for you is slower. Do the steps |
| "All the tests pass" | Tests don't show a dropdown behind another element, or a slow query |
| "Extra tests do no harm" | The owner reads each one. Merge or delete them |
| "It's a small change" | Then each step takes a minute |
| "The app won't start here" | Try the commands above. If it still fails, put the error under **Not checked** |
| "The GIF already shows it" | Not if the task or the owner asked for a sandbox. Start it |
| "I'll say the interface is untested" | Only after you tried and can say what stopped you |
