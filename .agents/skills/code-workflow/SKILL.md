---
name: code-workflow
description: Use when making any code change in hexrepo that ends in a pull request - a feature, bug fix, refactor or task from a board - including when the code is already written, the tests pass, or the owner wants the pull request quickly.
---

# Code workflow

The owner reviews the pull request, not the code as you write it. Everything here exists so that review is quick and finds nothing you could have found.

Do the five steps in order. Fix what you find without asking, unless the fix changes what the owner asked for. Steps 2 to 4 also apply when the work was finished before you read this.

## 1. Build it and open a draft

1. Read the `hexrepo-architecture` skill to see where the code goes, and decide the layer of each part before you write it. For `openhands`, `pi_roam` or the cluster, read their skill too.
2. Branch from an updated `origin/main`. Use a separate worktree if other work is in the checkout.
3. Write a failing test, then the code. Run the project's tests and lint.
4. Commit only when both pass. Push, then `gh pr create --draft`, with the link to this conversation in the description.

**Find the link to this conversation** for where you are running. The owner opens it to see what was asked and decided:

| You are in | Link |
|---|---|
| OpenHands, whichever agent runs in it | `node .agents/skills/code-workflow/scripts/conversation.mjs` prints it |
| Pi Roam | `https://roam.jwnwilson.co.uk/at/w/<session>?app=pi.coding.app`. Your instructions say "You are in session `<session>`" |
| Claude Code's desktop app | The `link` that the `get_session` tool of `ccd_session_mgmt` gives for `self`. Put it in backticks, because GitHub removes `claude://` links: the owner pastes it into a browser |
| Claude Code on the web | The `https://claude.ai/code/...` address of this session |
| Claude Code in a terminal | No link exists. Give `claude --resume <$CLAUDE_CODE_SESSION_ID>`, and say it works only on that computer |

These open only for the owner, so they are safe in a public repo. Never make a conversation public or paste its text to get a link. If you can't find it, write `No link: <what you tried>`, and never guess an address.

If the owner said not to push, do steps 2 to 4 and stop there.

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

If an app's port is taken, use another one. The Compose files fix the database's port and container name, so if those are taken, use a temporary copy of the file with both changed, and point `DB_URL` at it. Don't stop what is using them. Before you migrate, wait for Postgres: `docker compose -p mytask exec -T db timeout 60 sh -c 'until pg_isready -q -h 127.0.0.1; do sleep 1; done'`. If it fails, read `docker compose -p mytask logs db`. When you finish, stop what you started, except what the owner will use to [try the change](#start-a-sandbox): `docker compose -p mytask down -v`.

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

The owner tries the change here before merging. **Every change to something that runs in a browser or answers requests gets an address to try**, including pages inside OpenHands and Pi Roam, such as the task board.

A change with nothing to open has no address: documentation, CI, Terraform, manifests or a command. Give the command that shows it working instead, or for CI, the link to its run. For anything else:

- **`SANDBOX_URLS` is set** (OpenHands on the home cluster): start a sandbox as below. Its address needs the owner's login.
- **It isn't set:** there is no hosting. Leave the app running with the settings that show the change, and give its `http://localhost:<port>` address, which computer it works on, and the commands that start it again. Begin them with `git worktree add --detach <new folder> origin/<branch>`, because your own worktree may still have the branch. In Pi Roam the owner can't reach that address, so give only the commands.

**If the app needs Notion or another live service, give it made-up data instead of skipping the sandbox.** What you ran for the pictures is what the owner can try: serve that page and its made-up answers from one small server, and pass its port as `--api`, without `--dir`. Never use real data or keys for it.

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
- There are three addresses, and a new sandbox replaces the oldest. When OpenHands restarts, sandboxes start again from the same build, so keep the `dist` folder. Backends, their databases and made-up servers don't come back, so tell the owner to ask you for a restart if the address says the backend has stopped.

If it fails, put the error in the pull request, and the commands to start the app. Never use a public tunnel instead.

**Test account.** On the owner's computer, give the command that creates a local account instead. All sandboxes share one, saved outside the repo. After migrating `aipet_be`, add it to the new database, from that project's folder:

```bash
F=$SANDBOX_STATE/test-login
[ -s $F ] || (umask 077; echo "sandbox@example.com $(openssl rand -hex 12)" > $F)
read -r U P < $F
DJANGO_SUPERUSER_USERNAME=$U DJANGO_SUPERUSER_EMAIL=$U DJANGO_SUPERUSER_PASSWORD=$P PYTHONPATH=src uv run manage.py createsuperuser --noinput
```

"That username is already taken" means the account is already there. Sign in with it yourself first. In the pull request, put only the command that shows it to the owner, never the password:

```bash
kubectl exec -n openhands canvas-0 -c canvas -- cat /home/openhands/.openhands/sandboxes/test-login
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

## Conversation
<the link to the conversation that made this, and which tool it opens in. If another conversation continues the work, keep this one and add yours>

## Try it
<the sandbox's address, or the localhost one and the commands that start it. Then what to click or call there, and how to get the test account if the app has its own login> or "Nothing to open: <what kind of change it is, and the command that shows it working>"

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

Check the description before you mark the pull request ready:

```bash
gh pr view --json body --jq .body | node $S/check-description.mjs
```

CI runs the same check once it is ready. If that fails, fix the description, then push an empty commit: editing alone doesn't run it again, and a failed check blocks the merge.

Run `gh pr ready`, then wait for the checks and automatic reviews. Fix what fails. Check each review comment before acting on it: fix it, or reply with the reason you won't.

Then tell the owner it is ready, with the link. **Never merge it yourself**, because merging can deploy it, unless the owner asks for that pull request by name.

## When you want to skip a step

| Thought | Instead |
|---|---|
| "It's late and they want it soon" | A pull request the owner has to test for you is slower. Do the steps |
| "All the tests pass" | Tests don't show a dropdown behind another element, or a slow query |
| "Extra tests do no harm" | The owner reads each one. Merge or delete them |
| "It's a small change" | Then each step takes a minute |
| "The app won't start here" | Try the commands above. If it still fails, put the error under **Not checked** |
| "The GIF already shows it" | The owner wants to try it. Start the sandbox |
| "It needs Notion, so no sandbox" | The pictures came from a page that ran. Serve that one, with its made-up data |
| "I'll say the interface is untested" | Only after you tried and can say what stopped you |
