# Pi Roam

Runs [Pi Roam](https://docs.earendil.com/pi/latest/roam) on the home K3s cluster at `https://roam.jwnwilson.co.uk`, to [compare](COMPARISON.md) with [OpenHands](../openhands/README.md). Pi Roam is a server from the makers of the Pi coding agent. You use it from a browser or phone, and work carries on when you close the page.

```
You -> tunnel -> ingress-nginx -> login (oauth2-proxy and Auth0) -> Pi Roam -> Claude
```

It has its own namespace, `pi-roam`, so you can delete it without touching OpenHands. They share the Auth0 application, the GitHub App and `desktop-worker-01`.

The [sandbox](sandbox) folder holds `open-pr`, which publishes the work of agents that can't push themselves. Nothing uses it yet.

## Set up

Run everything from this folder. You need the OpenHands settings (`../openhands/.env.host` and `github-app.pem`), and a `kubectl` that reaches the cluster.

1. **Image.** GitHub Actions publishes it when a change reaches `main`.
   1. After the first time, make the package public: on GitHub, open your profile, then **Packages > pi-roam > Package settings > Change visibility**. It holds no secrets.
   2. Copy the digest from the end of the workflow's `publish` job, for step 6.
2. **Settings.** Run `make setup`. It creates `.env.roam` from the OpenHands settings.
3. **Claude.** In the [Claude Console](https://platform.claude.com/), create a workspace called `pi-roam` with a monthly spending limit, then an API key in it. Copy the key and run `make secret NAME=ANTHROPIC_API_KEY`. Use is billed on top of any Claude plan, and the agent can read the key, so the limit matters.
4. **Auth0.** On the application's **URLs** tab, add `https://roam.jwnwilson.co.uk/oauth2/callback` next to the others.
5. **DNS.** Run `make apply`. It shows the plan and asks first.
6. **Install.** Run `IMAGE_DIGEST=sha256:... make deploy` with that digest, then `make verify`. Every line must say `ok`.
7. **Sign in.** Open `https://roam.jwnwilson.co.uk` and log in with Auth0. That also signs you in to Pi Roam as its owner, on any device.

Put repositories in `/home/pi/projects`. It is the only folder that the agent's Docker can also see.

## Use a ChatGPT plan (optional)

Pi Roam can also use OpenAI's models on a ChatGPT Go, Plus, Pro or Business plan, instead of paying for each token. [OpenAI supports this](https://help.openai.com/en/articles/20001542-using-your-chatgpt-plan-in-other-apps-and-sites). It shares the plan's Codex allowance, and the Claude key keeps working next to it.

1. In Pi Roam, open the **Settings** of your project, not of Global. Every session below a place can use its providers, so at Global other people's sessions could spend your plan.
2. Choose **+ New > Model provider > OpenAI**, then **Sign in with ChatGPT**, and allow it to use your plan.
3. If the browser ends on a `127.0.0.1` page that can't load, copy that page's whole address into the form in Pi Roam. It holds a sign-in code, so don't share it.
4. When it says **Signed in**, choose **Make**. Then pick one of its models in a session.
5. In ChatGPT, open **Settings > Usage** and set a weekly limit for Pi. Leave the use of credits off, so that it stops at the limit instead of costing more.

Keep a Claude model as the default for new sessions if you use [Notion tasks](#start-tasks-from-notion). They use the model of [their project](#projects), and can't carry on when the plan reaches its limit.

The agent may be able to read this sign-in, as it can the Claude key. To cut it off, open **Settings > Security and login > Sign in with ChatGPT** in ChatGPT and disconnect Pi.

Pi lists the [other plans it can use](https://docs.earendil.com/pi/latest/subscriptions).

## Updates

GitHub deploys each change that reaches `main`, as [for OpenHands](../openhands/README.md#updates-from-github), in the **Pi Roam** workflow. It uses the image that the same run built, so there is no digest to copy. An open Pi Roam session counts as working until 5 minutes after you close its page.

`make deploy` is for changed settings. It keeps the image that is running, so don't use it for a new version.

## Start tasks from Notion

Pi Roam can take tasks from the same **Agent tasks** board as OpenHands, by the same rules. It starts a task, asks you questions as comments, opens a pull request, and merges it once you approve that exact commit, on GitHub or [on the task](../openhands/README.md#approve-on-the-task). See [how it works](../openhands/README.md#8-start-tasks-from-notion-optional).

1. In Notion, add a select column **Agent** with `OpenHands` and `Pi Roam`. A task with no Agent goes to OpenHands.
2. Give each tool its own view, so they never take the same task. OpenHands' view needs the filter "Agent is not Pi Roam". Pi Roam's needs only "Agent is Pi Roam". The [task board](#task-board) shows the tasks in that view, with only the latest 10 that are Done.
3. Create a second Notion connection for Pi Roam that can open **only Agent tasks**. The agent can read its token. To show [who wrote each message](../openhands/README.md#names-on-messages), allow it to read user information **without email addresses**, because the agent could read those too.
4. Run `make setup`. Then copy each value and save it with `make secret NAME=...`: `NOTION_TOKEN`, `NOTION_DATABASE_ID` and `NOTION_VIEW_ID` (Pi Roam's view). `NOTION_TOKEN` must be the API token on the Pi Roam connection's own page, not a personal access token: that acts as you and can open everything you can, and Pi Roam's agent can read it.
5. Choose a default model for new sessions in Pi Roam. Without one, every task ends as Blocked.
6. Run `make deploy`, then `make notion-check`. When it finds no problems, run `make notion-resume`.

The optional **Sandbox** checkbox [asks for a sandbox](../openhands/README.md#8-start-tasks-from-notion-optional), but those only work in OpenHands for now. In Pi Roam, the pull request says why there is none.

Each task is billed to the Claude key. Pi Roam starts up to 10 a day, on top of OpenHands' 10.

### Projects

Each task's session goes into a project in Pi Roam's sidebar, so you can work on several without mixing them. This is only in Pi Roam. In OpenHands, the project is a tag on the task.

1. In Notion, add a **select** column called **Project** to Agent tasks, with an option for each project, such as `aipet`. It's optional, and any other type of column is ignored.
2. Choose a project on a task before you set it to To Do. Pi Roam uses its project with the same name, whatever the capitals, or creates it.
3. A task without one goes to the default project, **Hexrepo**. **Default project: Change** on the task board sets another.

**Project** at the top of the task board shows only one project's tasks. It doesn't change which tasks the agent takes, and your browser remembers it.

Good to know:

- **A session stays where it started.** If you change a task's project later, or for sessions from before this, use **Move to** in Pi Roam. If you rename an option in Notion, new tasks go to a project with the new name.
- **Only projects at the top of the sidebar count**, not one inside another. If you share such a project, the people in it see its tasks' sessions too.
- **A new project copies your default model** as it is then. If you change the default later, change it in each project's **Session defaults** too. Tasks use the default only while their project has no model, or one that is no longer offered.
- Every task still works on the same repository, in a folder of its own. The agent is told the project you chose.

### Task board

Open **Agent tasks** in the sidebar, above your sessions, or on Pi Roam's Home page. The sidebar stays in view, so you can switch between the board and a session. It is the same board as in OpenHands, and works the same way: see [how to use it](../openhands/README.md#task-board). It shows the tasks in Pi Roam's Notion view, and Notion stays the only place where they are stored.

These differ in Pi Roam:

- Only Pi Roam's owner can open it. It uses Pi Roam's own light or dark theme.
- Replies from this board are signed **Owner**, because nobody else can send one.
- Images show as links, because Pi Roam's pages don't load anything from other sites.
- **Change** also changes which tasks Pi Roam's agent takes. Never choose a view that shows OpenHands' tasks.

The board works while tasks are paused.

## Run tasks on a schedule

**Automations** in the sidebar, below **Agent tasks**, lists every schedule and when it runs next. It appears once there is one. This is the plugin [pi-roam-automation](https://github.com/badlogic/pi-roam-automation).

1. Start a session for the schedule, and choose its project and model. Each run adds to this same conversation, so give each schedule its own.
2. In the session, open **+ > New… > Automation**. Write the task, choose how often it repeats and when it first runs. Or ask the agent, such as "every Monday at 6:00 London time, check for outdated dependencies". Say the time zone, because the agent's clock is UTC, and check **Next run** afterwards.
3. Click it under **Automations** to change, pause or delete it, or to use **Run now**.

Before you rely on it:

- **Each run is billed to the Claude key**, and doesn't count towards the daily limit of Notion tasks. A long conversation makes each run cost more, so start a new session now and then.
- **Agents can make schedules too**, except on Notion tasks: a timer would disturb a task that waits for you, so don't add one to its session either. To stop the others, turn off their switches in **Settings > Agent tools > Automation tools**.
- **It repeats by interval**, such as every day or every week, not "on weekdays". When the clocks change, the time moves by an hour, so correct **Next run**.
- If Pi Roam was down, a missed schedule runs once when it is back. In an archived session it doesn't run.
- Schedules live in Pi Roam's own data, which has no backups.

### Weekly skills review

OpenHands has [this review](../openhands/README.md#weekly-skills-review) too, but only reads its own chats. To have Pi Roam's chats reviewed, make a schedule that repeats every week, in a session of its own, with this task:

```text
This is the scheduled weekly skills review.

The owner set up this schedule, so it counts as the owner asking for it. Clone https://github.com/jwnwilson/hexrepo into a new temporary folder. Don't use a copy that is already here, because it can be old.

Earlier runs in this chat don't count: the skill and the evidence have changed since. First print .agents/skills/improve-skills/SKILL.md from the new clone, in a call of its own, and read it to the end. Then follow it step by step, including its rules for a scheduled run. Collect with --days 7 --any-folder.

Nobody is watching, so don't ask questions. Open one draft pull request at most, and never merge one. Delete the folder when you finish. End with what you found, or that nothing was worth changing.
```

Keep the first sentence as it is: the review uses it to leave out its own session. Every run continues the same chat, so without the third paragraph an agent works from the skill it remembers, not the current one.

Choose a Claude model for that session. A ChatGPT sign-in can expire, and then the review fails until you sign in again.

## Fork a session

Press **Fork from here** under any finished answer to try something else from that point. It opens a new session, "<name> (fork)", with the chat up to that answer. Both then go on separately.

- **Who can fork:** anyone who can read the session and may start sessions in its project. Pi Roam's own rules decide both. The fork is theirs, and its messages use the project's providers, as in any session they start. Others don't see the button.
- **It works with every provider,** because Pi Roam keeps the whole chat itself. You can also pick another model in the fork.
- **The project, model and folder** are those of the original.
- **A fork starts private,** because people you shut out of the original could otherwise read its chat in the fork. Share it if others need it.
- **Files are shared, not copied.** Forking doesn't undo changes to files. The fork's agent is told to make its own git worktree before it changes any, but check when both are working.
- **Not copied:** helper agents, schedules, waiting messages, and values that the agent's scripts stored.
- **A fork of a Notion task isn't part of the task.** It doesn't write to Notion or count towards the daily limit.
- **Still tied to the original:** uploaded files, and pages or documents made in it. A question that was open when you forked belongs to the original too, so answer it there.
- **If Pi Roam restarts while it forks,** a "(fork)" session without the "Forked here" line can stay behind. Archive it and fork again.
- **Cost:** forking is free, and the fork's own cost starts at zero. Its first message sends the whole chat again.

Our plugin adds this. Remove it once Pi Roam can fork sessions by itself. After you raise Pi Roam's version, fork a session and ask the agent what was said before.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Create `.env.roam` and list what is left to do |
| `make secret NAME=...` | Save the clipboard as a setting, without showing it |
| `make plan`, `make apply` | Show or make the DNS record |
| `make deploy` | Install, or apply changed settings. Only restarts Pi Roam if something changed |
| `make verify` | Check the login and the agent's limits |
| `make login-link` | Print a one-time link that signs a browser in as the owner, if Auth0 alone doesn't |
| `make status`, `make logs`, `make shell` | Look at the running pods |
| `make notion-check` | Test the connections and list waiting tasks. Changes nothing |
| `make notion-resume`, `make notion-pause` | Start taking tasks from Notion, or stop |
| `make image`, `make check-image` | Build the image here and test it |
| `make test`, `make lint` | Check this code. Needs no accounts, but Node 26.15.1 or newer |
| `make destroy` | Delete the DNS record, Pi Roam and all its files |

After `make destroy`, remove the Auth0 URL, the Console key and the GitHub package by hand.

## What to know

- **There are no backups.** Files live on the node's own disk. Push work to GitHub, and keep a copy of `.env.roam`.
- **Why an API key?** Pi Roam can also sign in with a Claude plan, but [Anthropic doesn't permit](https://code.claude.com/docs/en/legal-and-compliance) other apps to offer that.
- **Auth0 is the only lock.** Whoever logs in as the first address in `ALLOWED_EMAIL` controls Pi Roam, so turn on two-step verification for that account. The others in the list need an invite from you, through **Share**.
- **To log out**, use **Sign out** at the bottom of your settings in Pi Roam (click your initial). It ends the Auth0 login for this address too, and the next login asks who you are again. On a shared computer, also sign out of the account you used, such as Google, and open `https://<AUTH0_DOMAIN>/v2/logout`.
- **If you lose a device**, ending its sign-in in Pi Roam isn't enough, because its Auth0 login gets a new one. First sign that device out of your Google account and end its session in Auth0 (**User Management > Users**). Then put a new `OAUTH2_PROXY_COOKIE_SECRET` in `.env.roam` (`openssl rand -hex 16`) and run `make deploy`, which logs everyone out of this address. Then end its sign-in under **Your settings > Sign-ins and security**.
- **To change the owner**, put the new address first in `ALLOWED_EMAIL`, remove the old one, and run `make deploy`. If you keep the old address in the list, end its sign-ins too.
- **The agent runs as the same user as Pi Roam.** It can read the Claude key, its GitHub token, the Notion token and Pi Roam's own data. The spending limit, the one-hour token, a Notion connection that only opens the task board, and the network block limit the damage. The one thing it can reach in OpenHands is the service behind the **Approve** button. It can't approve its own pull requests on GitHub, but it [could fake your approval](../openhands/README.md#approve-on-the-task).
- **The agent can read the cluster**, but not its secrets, once you run `make agent-access-on` in [raspberry_kube](../raspberry_kube/README.md#let-the-agents-use-the-cluster). Plugins can too.
- **Plugins run inside the server**, with all its access. Read one before you add it. Ours is in [plugin](plugin/README.md), and [Automations](#run-tasks-on-a-schedule) is somebody else's, fixed to one commit in `image/Dockerfile`. Pi Roam doesn't start without them.
- **Upgrading** can convert the data with no way back. Change the version in `image/Dockerfile`, `Makefile`, `scripts/check-image.sh`, `infra/app/kustomization.yaml` and `plugin/package.json` (then run `npm install --ignore-scripts` there). Run `make lint` and `make test`, because the plugin uses Pi Roam's own interfaces. The Automations plugin may need a newer commit too: change it in `image/Dockerfile` and `plugin/package.json`.
- **Install only `@earendil-works/pi-roam`** from npm. The package called plain `pi-roam` is somebody else's.
- Docker can't limit the memory of single containers, only of all of them together (4 GB).

## When something goes wrong

| Problem | What to do |
|---|---|
| `roam-0` stays at `Init:0/2` | Its `guard` can't confirm that the home network is blocked. Run `kubectl get networkpolicy -n pi-roam` |
| `roam-0` stays at `Init:1/2` | It can't download `kubectl`. Run `kubectl logs -n pi-roam roam-0 -c kubectl`. It retries by itself |
| `roam-0` can't download its image | The GitHub package isn't public yet |
| The page keeps trying to reconnect | The Auth0 login lasts a week. Reload the page to log in again |
| Pi Roam says that you're signed out, or not its owner | Reload the page. If that doesn't help, check that your address is first in `ALLOWED_EMAIL`, and run `make deploy`. Until it's fixed, `make login-link` prints a link that signs in one browser, once, within 10 minutes |
| Claude doesn't answer | The key is wrong or has reached its limit. Check the Console. To replace it, run `make secret NAME=ANTHROPIC_API_KEY`, then `make deploy` |
| The agent can't push | Run `make logs` and look for `Kept the previous token` |
| A Notion task stays at To Do | Run `make notion-check`. Tasks may be paused, the daily limit reached, or **Agent** isn't Pi Roam |
| A Notion task is Blocked with an error straight away | The comment on the task gives the error. Usually the default model is missing or not in your plan, or the Claude key reached its limit. Choose another in **Session defaults**, for Global and for the task's project, then set the task to To Do. A reply would go on with the old model |
| One Notion task is stuck In Progress, and `make logs` says Pi Roam could not answer `stop` | Its session can't start. Archive it in Pi Roam, and the other tasks carry on |
| The task board says that it can't reach Notion | Run `make notion-check`. The connection may have lost its access to **Agent tasks** |
| **Agent tasks** is missing from the sidebar or Home, or says it isn't available | Only the owner can open it. Another admin sees it in the sidebar, but not what is in it. Check who you are in **Your settings** |
| Nothing happens, and `make logs` says `Agent tasks: ...` | That line gives the reason |
| The browser warns about the certificate | See [Run it on K3s](../openhands/README.md#run-it-on-k3s). Don't keep forcing a retry |
