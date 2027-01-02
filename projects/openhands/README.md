# OpenHands

Runs [OpenHands Agent Canvas](https://github.com/OpenHands/OpenHands) behind an Auth0 login. The agent works on GitHub repositories and opens pull requests for you to approve.

The main install is on [the home K3s cluster](#run-it-on-k3s), at `https://agents.jwnwilson.co.uk`. A Hetzner server can run the same thing, alongside or instead, at `https://agents-vm.jwnwilson.co.uk`. It was [removed](#stop-using-the-hetzner-server) on 2026-12-31, and `make up` creates a new one.

```
You -> Traefik (HTTPS) -> oauth2-proxy (Auth0, one allowed email) -> OpenHands -> Claude Code
```

- [Run it on K3s](#run-it-on-k3s)
- [Set up from nothing](#set-up-from-nothing), on Hetzner
- [Tear down and rebuild](#tear-down-and-rebuild)
- [Stop using the Hetzner server](#stop-using-the-hetzner-server)
- [Commands](#commands)
- [How it is kept safe](#how-it-is-kept-safe)
- [When something goes wrong](#when-something-goes-wrong)

## Set up from nothing

Run everything from this folder, on a Mac. `make setup` can be run as often as you like: it creates what it can and lists what is left.

### 1. Prepare this computer

```bash
brew install uv awscli gh
brew install hashicorp/tap/terraform
aws login
gh auth login
make setup
```

This creates `.env.host` and `infra/tf/terraform.tfvars`, and generates the random secrets. Both files are private and git ignores them.

If you have a backup of the [private files](#private-files), put them here instead and skip to step 5.

### 2. Auth0: who can log in

1. In the [Auth0 dashboard](https://manage.auth0.com/), create an application called `OpenHands` of type **Regular Web Application**.
2. **URLs** tab: set the allowed callback URL to `https://<UI_HOST>/oauth2/callback`, then save.
3. **Connections** tab: leave only Google on.
4. **Settings** tab: put the domain in `AUTH0_DOMAIN` and the client ID in `OAUTH2_PROXY_CLIENT_ID`.
5. Reveal and copy the client secret, then run `make secret NAME=OAUTH2_PROXY_CLIENT_SECRET`.
6. Set `ALLOWED_EMAIL` to the Google address you will log in with, and `ACME_EMAIL` to a contact address for the certificate.

### 3. Hetzner: the server

1. In the [Hetzner console](https://console.hetzner.com/projects), create a project called `openhands`.
2. **Security > API tokens**: generate a **Read & Write** token and copy it.
3. Run `make secret NAME=HCLOUD_TOKEN`.

### 4. GitHub: what the agent can reach

1. Create a [GitHub App](https://github.com/settings/apps/new). Turn its webhook off and give it these repository permissions:

   | Permission | Access |
   |---|---|
   | Contents, Pull requests, Commit statuses | Read and write |
   | Actions, Checks, Metadata | Read |

2. Put the App ID in `GITHUB_APP_ID`.
3. **Install App**: install it on the repositories you want. The number at the end of the address you land on is `GITHUB_APP_INSTALLATION_ID`.
4. **Credentials > Key pairs > New key**: save the downloaded file here as `github-app.pem`.
5. List the repositories in `GITHUB_REPOSITORIES`, such as `hexrepo,aipet`.
6. If you gave the App a different name, change it in `infra/host/gitconfig` too.
7. Run `make protect-main`. It makes the default branch of each one need an approval from someone other than the last person to push, so the agent can't merge its own work.

### 5. Create the server

The domain's zone must already exist in Route 53. If it isn't `jwnwilson.co.uk`, add `dns_zone = "example.com"` to `infra/tf/terraform.tfvars`.

```bash
make up
```

It checks the settings, shows the plan and **asks before creating anything that costs money**. Then it creates the server, firewall and DNS record, installs everything, and runs the security check. Allow about 10 minutes.

If the chosen size is sold out, set `server_type` and `location` in `infra/tf/terraform.tfvars`. In December 2026 the default `cx23` cost about €8.50 a month with backups, an address and VAT. It has 4 GB of memory, which suits small tasks but not browser tests.

### 6. Connect Claude

```bash
make claude-login
```

Open the link it prints, sign in, and paste the code back into the terminal. It then makes Claude Code the agent for new conversations.

The agent shares your plan's usage limits, and the login lasts about four weeks. Run the same command to renew it. To pay by usage instead, skip this step and add an Anthropic API key in OpenHands' settings.

### 7. Open it

Open `https://<UI_HOST>` and log in with Google. OpenHands connects to this server by itself.

Don't choose **Connect to OpenHands** or **OpenHands Cloud**: that switches the page to their paid service instead of this server.

### 8. Start tasks from Notion (optional)

Add a task to one Notion view, and an agent starts on it. It asks you a question or finishes a pull request, then comments on the task. Reply there and the same agent carries on. When you approve the pull request, on GitHub or [on the task](#approve-on-the-task), the server merges it.

| Status | Set by | Means |
|---|---|---|
| Backlog | You | A rough idea. Never starts |
| To Do | You | New, or waiting its turn. Starts once nobody has edited it for about three minutes |
| In Progress | Server | The agent is working |
| Blocked | Server | It needs your answer, or something failed. A comment usually says which, with the error if the agent stopped with one |
| In Review | Server | The pull request is ready for you |
| Done | Server | Merged. Set it yourself if you merged while the agent was working |
| Closed | You, or the agent when you ask it to | Won't be done. Its pull request is closed without merging |

**To set it up:**

1. In Notion, create a full-page database called **Agent tasks** with these columns:

   | Column | Type |
   |---|---|
   | Name | Title |
   | Status | Status, with the seven options above. If your database is from before **Closed**, add that option to use it |
   | Pull request | URL |
   | Conversation | URL |
   | Archived | Checkbox. Optional, to archive tasks |
   | Sandbox | Checkbox. Optional, to [ask for a sandbox](#try-a-pull-request-in-a-sandbox) |
   | Owner | Person. Optional, for who should answer and review. In Pi Roam, they [get a message](../pi_roam/README.md#messages-to-a-tasks-owner) |
   | Task ID | ID, with a prefix such as `HEX`. Optional, to number tasks |

2. Make **To Do** the default status.
3. Add a view called **For agents**, without a filter on Status. The server and the [task board](#task-board) only see tasks in this view. No agent starts a task in **Backlog**.
4. Create an internal connection in the [Notion developer portal](https://www.notion.so/profile/integrations). Allow it to read and update content, and to read and insert comments. To show [who wrote each message](#names-on-messages), also allow it to read user information, including email addresses.
5. Give the connection access to **Agent tasks** and nothing else.
6. Copy its token, then run `make secret NAME=NOTION_TOKEN`.
7. Open the view as a full page. From its address, save two values of 32 characters:
   - the one before `?v=`, with `make secret NAME=NOTION_DATABASE_ID`
   - the one after `?v=`, with `make secret NAME=NOTION_VIEW_ID`
8. Run `make deploy`, then `make notion-check`. It tests the connections and lists the To Do tasks, but changes nothing.
9. Run `make notion-resume` to let it start tasks.

**Working with it:**

- **Limits:** one task at a time, up to 10 new ones a day (UTC), and 90 minutes for each turn. Replies come before new tasks and don't count towards the 10. The task board says when the limit is reached. To change it, edit `MAX_TASKS_PER_DAY` in `src/harness_helper/domain/rules.py`. Tasks go to the first repository in `GITHUB_REPOSITORIES`.
- **Replying:** write a normal comment on the task's page. Don't resolve it until the agent has answered, because Notion hides resolved comments from the server. Comments on GitHub don't reach the agent.
- **Task IDs:** with the **Task ID** column, Notion numbers every task, including existing ones. The task board shows the number, and conversations are called `HEX-7 - Fix the footer`. Without the column, they have only the title. A conversation follows a new ID or title within about a minute, while tasks aren't paused and the task is in the view, and not in Backlog, Done or archived. If you rename a conversation yourself, your name stays until the ID or title changes. The first time this runs, it names the conversations of all open tasks.
- **Asking for a sandbox:** add a checkbox column called exactly **Sandbox**, also to an existing database, and tick it before the task starts. The agent then leaves the app running for you to try. This only works on the home cluster: on Hetzner, the pull request says why there is none. Pi Roam [has its own rules](../pi_roam/README.md#tasks-that-need-a-sandbox). Without the tick or the column, you can still ask for one in the task's text or a comment. Otherwise you get screenshots, a GIF, or saved requests and output, as the [code-workflow skill](../../.agents/skills/code-workflow/SKILL.md#start-a-sandbox) says.
- **If nobody answers:** when a task has been Blocked or In Review for 1, 3 and 7 days, the agent looks at it again. It goes on if it can, for example if a check failed or `main` changed, and otherwise it comments with what it needs from you. The task keeps its status meanwhile, so you can still approve it. Your answer starts the count again. Each look is a normal turn, so it costs the same, and new tasks and replies go first. To change the days, edit `CHECK_AFTER` in `src/harness_helper/domain/waiting.py`.
- **Changing the task:** the agent gets your new text with your next reply. An edit alone doesn't wake it.
- **Approving:** choose **Approve** on the task board, also while the task is Blocked, or comment **approve** on the task in Notion, once you have [set that up](#approve-on-the-task), or approve on GitHub. Your approval is final. The server merges that exact commit once its checks pass, even if you also left a comment, so reply first if you still want changes. On GitHub, open the pull request, go to the **Files changed** tab, choose **Review changes** (GitHub may call it **Submit review**), select **Approve** and submit.
- **Finding the pull request:** the task links to it within about 30 seconds after the agent opens it, also while it is a draft.
- **Dropping a task:** tell the agent in a comment, such as "Close this task, I don't want it". It cleans up, then the task becomes **Closed** and its pull request is closed without merging. Or set **Closed** yourself: that stops the agent, and the pull request is closed within about a minute, if an agent on that server worked on the task. The branch stays. A pull request that you linked from another branch stays open. An agent can't do this in the first turn of a new task: it has to ask you.
- **Starting again:** set the task to To Do. That begins a new conversation on the same branch.
- **Pausing:** `make notion-pause` stops new tasks, replies and merges. The current turn finishes. Pull requests of closed tasks are closed after you resume.

**Before you turn it on:**

- Keep the board private. Anyone who can edit it can tell the agent what to do.
- Don't put secrets in tasks. They can end up in a public pull request.
- Anthropic [prefers an API key](https://support.claude.com/en/articles/13189465-log-in-to-your-claude-account) over a Claude plan for third-party tools, and its [consumer terms](https://www.anthropic.com/legal/consumer-terms) limit automated use of a plan. Check which one you should use.

## Tear down and rebuild

```bash
make destroy
```

This deletes the server, its backups, the firewall and the DNS record, and stops the billing. Conversations and the Claude login are lost. Push any work you want to keep first.

The Auth0 application, GitHub App, Hetzner project and branch rules stay. To rebuild, run `make up`, then steps 6 and 7.

### Private files

Git ignores these, so keep copies somewhere private, such as a password manager:

| File | What is lost without it |
|---|---|
| `.env.host` | Every setting and secret |
| `github-app.pem` | The GitHub App's key. You can create another |
| `approver-app.pem` | The key of the App that [records approvals](#approve-on-the-task). You can create another |
| `infra/tf/terraform.tfvars` | The server's size, location and SSH key |
| `infra/tf/terraform.tfstate` | Terraform's record of what it created. Without it, delete the server, firewall, SSH key and DNS record by hand before rebuilding |
| `~/.ssh/id_ed25519` | Access to the server |

## Give other people access

Each install has its own list, so someone can have access to one and not the other.

1. Add their Google address to `ALLOWED_EMAIL` in `.env.host`, or `.env.k3s` for the cluster. Use commas without spaces: `you@example.com,them@example.com`.
2. Run `make deploy`, or `make k3s-deploy`. This restarts OpenHands and interrupts running conversations.

To remove someone, delete their address and deploy again. They lose access straight away, even if they are logged in. They could have copied the Claude login or left something running through the agent, so if you no longer trust them, replace the login and rebuild too.

**OpenHands has no separate users here.** Everyone on the list can:

- read, change and delete every conversation
- run commands as the agent, and read its GitHub token and Claude login
- push branches and open pull requests on `GITHUB_REPOSITORIES`, but not merge to `main`
- on the cluster, read what the agent can read there, including your other apps' logs, and run things in the `agent-work` namespace

A Claude plan is for its owner only, so use an Anthropic API key with a spending limit before you add anyone.

## Run it on K3s

The same OpenHands and login, on the cluster's x86 node (`desktop-worker-01`), at `https://agents.jwnwilson.co.uk`. It has its own conversations, key and Claude sign-in. Nothing is shared with the Hetzner server except the Auth0 application and the GitHub App.

It needs steps 1, 2 and 4 of [Set up from nothing](#set-up-from-nothing), and a `kubectl` that reaches the cluster. The cluster must already have `ingress-nginx`, `cert-manager` with the `letsencrypt` issuer, and the [frp tunnel](../raspberry_kube/README.md#ingress---frp).

1. Run `make k3s-setup`. It creates `.env.k3s` from `.env.host`, with new secrets.
2. In Auth0, on the application's **URLs** tab, add `https://agents.jwnwilson.co.uk/oauth2/callback` next to the existing callback URL, and the one [for sandboxes](#try-a-pull-request-in-a-sandbox).
3. Run `make k3s-apply` for the DNS records. It shows the plan and asks first.
4. Run `make k3s-deploy`, then `make k3s-verify`. The first download is about 2 GB.
5. Run `make k3s-claude-login`, then open the address and log in.

| Command | What it does |
|---|---|
| `make k3s-deploy` | Install or update. Only restarts OpenHands if something changed |
| `make k3s-verify` | Check the login and the agent's limits |
| `make k3s-status`, `make k3s-logs`, `make k3s-shell` | Look at the running pods |
| `make k3s-claude-status` | Check the Claude login |
| `make k3s-notion-check` | Test the Notion connection and list the waiting tasks |
| `make k3s-notion-resume`, `make k3s-notion-pause` | Start or stop taking tasks and replies from Notion |
| `make k3s-destroy` | Delete the DNS record, OpenHands and all its files |

### Updates from GitHub

GitHub deploys to the cluster, but not to Hetzner. When a change to what runs there reaches `main`, the **OpenHands Harness Test** workflow tests it. If the tests pass, it:

1. Downloads the new images while the old version still runs. If that fails, the deploy stops and nothing has changed, secrets included.
2. Waits up to an hour until no agent is working, because a deploy restarts them.
3. Deploys, and says in its log how long the app was away.
4. Runs the same checks as `make k3s-verify`. If something fails, GitHub emails you.

- **While an app restarts,** opening or reloading it shows a page that says so, and that loads the app once it is back. The page is `infra/k3s/app/error.html`, which Pi Roam's login uses too. A tab that is already open shows the app as disconnected until then.
- **To deploy again, or without waiting,** open the workflow under **Actions** and choose **Run workflow** on `main`. **Don't wait** interrupts working agents.
- **If a deploy fails,** the next change tries again. GitHub compares with the tag `deployed-openhands` (or `deployed-pi-roam`), which moves after each deploy that passed.
- **To undo a change,** revert its pull request. That deploys too. An older deploy stops if `main` has a newer version.
- **Your settings never go to GitHub.** It keeps the ones on the cluster. After you change `.env.k3s`, run `make k3s-deploy` yourself. If a change needs a new setting, do that before you merge it.
- **It logs in with `KUBE_CONFIG`,** the secret that [aipet's deploy](../aipet/README.md#deployment) uses too. When its Rancher token expires, the deploy stops before it changes anything.
- The log is public, like this repo.

**To start tasks from Notion here:**

1. Follow [step 8](#8-start-tasks-from-notion-optional) until it says `make deploy`.
2. Run `make k3s-setup`. It copies the Notion settings to `.env.k3s`.
3. Run `make k3s-deploy`, then `make k3s-notion-check`.
4. Run `make k3s-notion-resume`. It pauses the Hetzner server first, because only one may take tasks. If you never had one, add `HETZNER=none`.

To replace a setting later, use `ENV_FILE=.env.k3s make secret NAME=NOTION_TOKEN`, then deploy.

What to know:

- **There are no backups.** Files live on the node's own disk. Push work to GitHub. Keep a copy of `.env.k3s` with the other private files.
- It is down whenever the node, the home broadband or the tunnel is.
- The agent can reach the internet and the Kubernetes API, but not the rest of the home network or other pods. If the pod stays at `Init:0/2`, its `guard` container can't confirm that. Look at the network policies with `kubectl get networkpolicy -n openhands`.
- **The agent can read the cluster**, but not its secrets, **and run things in the `agent-work` namespace**, once you run `make agent-access-on` in [raspberry_kube](../raspberry_kube/README.md#let-the-agents-use-the-cluster). Until then it can sign in and see nothing. The deploy stops if it finds that the agent could take over the cluster.
- Docker runs without root, inside a user namespace. It can't limit the memory of single containers, only of all of them together.
- If the certificate isn't ready after a few minutes, run `kubectl get order -n openhands -o yaml`. A `404` is a [known cert-manager bug](https://github.com/cert-manager/cert-manager/issues/8939). It tries again after an hour. Don't keep forcing it: each try can use one of the five certificates Let's Encrypt allows a week.
- Deploying an older version leaves newer parts running. To remove the task board, run `kubectl delete deployment,service,networkpolicy board -n openhands`.
- The node's name is in `canvas.yaml` and `board.yaml`.
- **To change the address,** allow its callback URL in Auth0. Change it in `infra/k3s/app/ingress.yaml`, `board.yaml` and `UI_HOST` in `.env.k3s`, then run `make k3s-apply`, `make k3s-deploy` and `make k3s-verify`. The old address stops working, and so do links to it. GitHub's deploy refuses to run until `make k3s-deploy` has saved the new address.

### Try a pull request in a sandbox

If you tick **Sandbox** on a [Notion task](#8-start-tasks-from-notion-optional), or ask for one, the agent leaves the app it changed running at `https://sandbox-1.jwnwilson.co.uk`, `sandbox-2` or `sandbox-3`, and puts the address in the pull request. You log in there with the same account as OpenHands.

If the app then asks for its own login, use the test account. All sandboxes share it, and this shows it:

```bash
kubectl exec -n openhands canvas-0 -c canvas -- cat /home/openhands/.openhands/sandboxes/test-login
```

```
You -> tunnel -> ingress-nginx -> sandbox-login (Auth0) -> port 8101 to 8103 in canvas-0 -> the app
```

To add them to an existing install:

1. In Auth0, on the application's **URLs** tab, add the callback URL `https://sandbox-*.jwnwilson.co.uk/oauth2/callback`. It covers all three. Don't shorten it to `*.jwnwilson.co.uk`, which would allow every site on the domain.
2. Run `make k3s-apply` for the DNS records.
3. Run `make k3s-deploy`. This restarts OpenHands once. Then run `make k3s-verify`.

A sandbox starts again after OpenHands restarts, but a backend it uses doesn't. It is replaced once three newer ones have started, and its old link then says so. In either case, ask the agent to start it again.

A sandbox runs code that nobody has reviewed, so don't type real passwords or keys into one.

## Stop using the Hetzner server

Do this once the cluster has worked well for a while. Nothing on the cluster needs the server.

1. If you use Notion tasks, run `make k3s-notion-resume` and wait for the server to finish its current one.
2. Push or copy anything you want from its conversations. **They aren't moved to the cluster.**
3. Run `make destroy`. It deletes the server, its backups and its DNS record, and stops the billing.
4. Delete the `HCLOUD_TOKEN` in the Hetzner console, and the server's callback URL in Auth0. Keep the Auth0 application and the GitHub App, because the cluster uses them.

Keep `.env.host`, `github-app.pem` and `infra/tf/terraform.tfstate`. The `make k3s-` commands read them. The last one shows that the server is gone.

You lose the fallback for when your home broadband, the tunnel or the node is down. `make up` creates a new server if you need one.

## Images, suggested replies, changes and logging out

An OpenHands App in `apps/chat-extras` adds four things, without changing OpenHands:

- **Images** the agent saved in its workspace show inside its messages. Click one to see it larger.
- **Suggested replies** appear above the message box when the agent is waiting. Click one to send it. They are also in the **Replies** tab of the side panel.
- **Changes** is a tab in the side panel. It lists each file changed on the branch, committed or not, with the lines added and removed. Click a file to see its code. The list updates when the agent finishes.
- **Log out** is the button beside the settings gear, at the bottom of the sidebar. The next login asks who you are again. On a shared computer, also sign out of the account you used, such as Google, and open `https://<AUTH0_DOMAIN>/v2/logout`. It doesn't log you out of open sandboxes, which have their own logins.

Claude is told how to do both in `infra/agent/CLAUDE.md`. A deploy copies that over `~/.claude/CLAUDE.md` for the agent, so make changes here, not there.

To look at one commit at a time, use the **Commits** tab. That is part of OpenHands.

To turn the App off, use **Customize > Apps**. The next deploy turns it on again.

Before you move to a new version of OpenHands, run `make check-canvas VERSION=...`. It looks for the parts the App relies on, but can't tell whether everything looks right. After the update, check one conversation by hand: an image, a reply, the **Changes** and **Replies** tabs and a reload. Open **Agent tasks** too. If something is missing, the chat itself still works.

## Fork a conversation

Point at a message and choose **Branch from here** to try another way without losing the first one. The new conversation remembers everything up to that message, and both can carry on.

- **From the agent's message,** the fork starts right after it. **From your own message,** it starts just before it, with your text ready to change.
- **Files are shared, not copied.** Going back in the chat doesn't undo changes to files. The fork's agent is told to make its own git worktree before it changes any, but check when both are working.
- **A fork of a Notion task isn't part of the task.** It doesn't write to Notion or count towards the daily limit.
- **Cost:** forking is free. The fork's first message reads the whole history again, which uses your Claude plan.
- **If it can't be done,** a message says why, and nothing is created. In the middle of a step, pick another message or wait.

By itself, OpenHands leaves a fork on the original's Claude session, so each would see the other's messages. On the home cluster, `src/harness/claude_fork.py` gives the fork a session of its own. `infra/agent/canvas_ui_tool.py` loads it into OpenHands' server. The Hetzner server doesn't have this, so don't fork there.

It works only with the server version it was tested with, and refuses to fork on any other. When `make check-canvas` says `FAIL  forking`, try these with the new version, then change `TESTED_VERSION`: fork from an early message, check that the fork doesn't know what came later, and use both conversations again after a restart.

## Task board

**Agent tasks**, in OpenHands' menu, shows your Notion tasks as a board. Both servers have one, and it needs [the Notion settings](#8-start-tasks-from-notion-optional).

- **Move a task:** drag it to **To Do**, **Backlog** or **Done**, or to **Closed** while that is shown. A phone shows one column at a time, with tabs to choose, so drag it to a tab, or open the task and choose its status. A task in **To Do** is picked up by an agent. **Done** shows the latest 10.
- **Closed tasks are hidden.** Choose **Show closed** to see the latest 10 in a column of their own. Your browser remembers the choice.
- **Edit a task or reply to the agent:** click it. It opens over the board, or in full screen if you prefer. Each task has its own address, so you can share or bookmark it. Your reply also appears as a comment in Notion, with your name, where Markdown signs such as `**` stay visible.
- **Markdown and images:** descriptions and messages are shown as Markdown. Notion's own blocks, such as callouts, toggles and tables, are shown too, without their colours. **Edit** shows the text as Notion sends it, with tags such as `<code>`. **Add an image** takes the `https` link of an image, not a file. If a description holds an image that was uploaded to Notion, the board shows it, but you can only edit that text in Notion. Images load from their own site when you open a task, so that site can see your visit.
- **Change the pull request:** open the task and choose **Change pull request**, or **Add a pull request**. See [which pull request a task uses](#which-pull-request-a-task-uses).
- **Other columns** of your database, such as a priority, appear in the task. Change them in Notion. **Project** also [groups the sessions in Pi Roam](../pi_roam/README.md#projects).
- **Archive a task:** use the button on its card or in the task. It leaves the board and agents ignore it, but it stays in Notion. **Archived** lists the latest 50, to restore them. This needs the **Archived** checkbox from step 8. A task in **In Progress** can't be archived.
- **Show another Notion view:** choose **Change** beside the view's name and paste the view's address. It must be a view of the same database. **Agents on that server then take tasks from it too**, so it must not show tasks that another tool takes, such as Pi Roam's: both could start the same one. Replies go to the tool that has the conversation. To move a task to the other tool, set its status to **To Do** again. If you later change `NOTION_VIEW_ID` and deploy, that one is used again.
- Notion stays the source of truth. The board shows the tasks in the same Notion view as the service, and refreshes every 15 seconds. If a task changed in Notion while you were editing, you choose which version to keep.
- **Backlog is always empty?** Your Notion view hides it. Remove the filter **Status is not Backlog** there. Until then, a task you move to Backlog leaves the board.
- **"This server is paused"** means that this server won't start your tasks. The other one may. Only one takes tasks at a time.
- **Approve a pull request:** open a task that is **In Review** and choose **Approve**. See [how approving works](#approve-on-the-task).
- It uses OpenHands' own login, so a misbehaving agent could use it to change or archive tasks or their links, choose another view, reply as you, or [approve its own code](#approve-on-the-task).

It is an OpenHands App in `apps/task-board`, turned off and on like the one above. Its server part is in `src/harness_helper`. After you change its page in `apps/task-board/src`, run `npm ci`, `npm run build` and `npm test` in `apps/task-board`, and commit `extension.js` too, which is the file OpenHands loads. Pi Roam's image includes the same file, so its board changes with the next image.

### Which pull request a task uses

A task normally uses the pull request from its own branch, `agent/notion-` and the page's ID, and the server adds the link as soon as the agent opened it, also while it is a draft. To use another one, such as one that already existed, change the task's **Pull request** link on the board or in Notion:

- **Before an agent starts, or with your next reply:** it continues on that pull request's branch.
- **After it stopped:** set the status to **In Review**. Approving and merging then use the linked one.
- It must be open, go into the default branch and be in the first repository in `GITHUB_REPOSITORIES`, not in a fork. Agents don't work on any other, and it isn't merged.
- If you change the link of a task that is or was **In Review**, your first approval is answered with a request to look and approve again. That is on purpose, because an agent may be able to change links on the board.

### Approve on the task

Open a task on the task board of OpenHands or Pi Roam, and choose **Approve**. That approves the pull request on GitHub at once, and the board shows whether it worked. The agent's server then merges it, once its checks pass.

- **In Review:** the button names the pull request and the commit. If newer code arrives while the task is open, the button goes away until you say that you looked again.
- **Blocked:** the agent waits for an answer. If it already opened a pull request, you can approve that as it is instead of answering. The task goes to In Review, and a draft is marked as ready before it is merged. If you approved it before but a check failed, approve again to retry.
- **No button?** On a task In Review, the board says why. You can always approve on GitHub.

You can also comment **approve** on a task that is **In Review** in Notion. The [harness helper](#the-harness-helper) records that on GitHub within about 30 seconds.

- Write only that word. "Approve once the title is fixed" goes to the agent as feedback.
- It covers the code as it was since the task went to In Review. If the code or the task's link changed after that, or you approve within seconds of it, it asks you to look and approve again.

Both ways:

- Only you count. OpenHands' board compares the email address of who is logged in with the one of your Notion user, so the Notion connection must be allowed to read email addresses.
- **An agent could fake an approval, and so merge its own code.** Pi Roam's agents share a pod with its board, so they can ask for one too, and OpenHands' may be able to use your login. The pull request's checks must still pass, and each approval is a comment on the task that names the commit.
- **Whoever can use your Notion account can approve code**, so turn on two-step verification there.
- It works while OpenHands runs on the home cluster, even with its tasks paused. A comment also covers tasks of the Hetzner server, whose own board has no button. When the cluster is down, approve on GitHub.
- The key is only in two containers: `harness-helper`, for comments, and `approver` beside the task board, for the button. Pi Roam can reach the second one on its own port, and nothing else in OpenHands.

GitHub only accepts an approval from someone other than the author, so this uses a second GitHub App. To set it up, after [Notion on the cluster](#run-it-on-k3s):

1. Deploy the latest version of everything that takes tasks: OpenHands, Pi Roam and, if you use it, Hetzner. An older one sends the word to the agent and doesn't merge. The Notion connection must also be allowed to read user information.
2. Create a [GitHub App](https://github.com/settings/apps/new) called `noel-hexrepo-approver`. For another name, first change `APPROVER_SLUG` in `src/harness_helper/adaptor/github.py`. Turn its webhook off, let only your own account install it, and give it **Contents** and **Pull requests**, both **Read and write**. Without Contents, GitHub doesn't count its approvals.
3. **Generate a private key**, which GitHub needs before it can be installed. This downloads a file.
4. **Install App**: choose **Only select repositories**, then only the first one in `GITHUB_REPOSITORIES`, which is where tasks go.
5. Run `make k3s-approver APP_ID=<number> KEY=~/Downloads/<file>.pem`, with the **App ID** from the App's page. It checks the App, finds you in Notion and saves the settings.
6. Run `make k3s-deploy`, then `make k3s-verify`, and delete the downloaded file.

**To turn it off,** remove the three `APPROVER_` lines from `.env.k3s` and run `make k3s-deploy`, or uninstall the App on GitHub.

### Approve a pull request without a task

Such as one from an ordinary chat. There are two ways:

- **On the board:** choose **Pull requests** at the top, then **Approve** beside one. It lists all that are open and go into main, except those from forks and those of a task, by its branch or link, which you approve on the task.
- **In a Pi Roam chat:** write "approve #234" to an agent on **This device**. It runs `approve-pr`, which also works for a task that waits for you, and for the task's own agent. That one is merged after the agent's turn. Agents in a sandbox can't.

Both approve the commit that was shown, and refuse if the code changed since. The [harness helper](#the-harness-helper) then merges it within about a minute after its checks pass, and marks a draft as ready first.

- **If a check fails or there are conflicts,** it waits, and is merged as soon as that is solved without new code. New code needs a new approval.
- **To take an approval back,** dismiss it or request changes on GitHub before it is merged.
- **An approval that you give on GitHub** doesn't merge a pull request without a task. Merge it there, or approve it here too.
- **Nothing checks that you really asked the agent.** Like the button, the command only trusts where it runs, so a misled agent could approve code, and a merge into main deploys it.

It needs the same setup as [approving on the task](#approve-on-the-task).

### Names on messages

Each message shows who wrote it, and the agent is told the names too. It still follows everyone's comments as if they were the owner's, so let only people you trust comment on **Agent tasks**.

- **Written in Notion:** shows the person's Notion name. The connection must be allowed to read user information.
- **Written on the board:** the board looks for a Notion user with the email address you signed in with, and signs your reply with that name. The connection must be allowed to read email addresses too.

Without the permission, or if the person isn't found, the message says **Someone**. So does a reply sent while Notion couldn't be asked for the name. An email address is never shown. After you change the permission in Notion, reload the board: nothing needs a restart. Replies sent from the board earlier keep the name they were sent with. If someone changes their name in Notion, OpenHands' board shows the new one after its next restart.

## The harness helper

A small program that does the jobs around the agents that must not be left to an agent. Every 30 seconds it does each job once:

1. Records your [approvals](#approve-on-the-task) on GitHub. Only on the home cluster.
2. Moves [Notion tasks](#8-start-tasks-from-notion-optional) along: starts them, passes on your replies, and merges what you approved.
3. Merges the [pull requests without a task](#approve-a-pull-request-without-a-task) that you approved. Only on the home cluster, and also while tasks are paused.

It runs beside OpenHands as a user of its own, so agents can't read its keys: the container `harness-helper` in `canvas-0` on the cluster, and `harness-helper.timer` on Hetzner. Its records are in a folder still called `notion-station`, its old name, so that nothing is lost.

The code is in `src/harness_helper`, in hexrepo's layers:

| Folder | Holds |
|---|---|
| `domain` | The rules, and in `interfaces.py` what they need from outside. Uses no network and no files |
| `adaptor` | Notion, GitHub, OpenHands, Pi Roam and the files with its records |
| `interactor` | What gets started: `openhands.py` for the jobs above, `pi_roam.py` for the same tasks in Pi Roam, `board_server.py` for the task board, and `approval_server.py` for its Approve button. They connect the rules to the adaptors |

**To add a job,** write its rules in `domain`, add an adaptor if it talks to something new, and add one line to `jobs` in `interactor/openhands.py`. A job that fails doesn't stop the next one. `tests/test_helper_layers.py` checks the layers.

## Weekly skills review

Once a week, each server looks for mistakes that hexrepo's skills could have prevented, using the [improve-skills](../../.agents/skills/improve-skills/SKILL.md) skill. It opens one draft pull request, or reports that nothing was worth changing. It never merges.

| Server | Runs at 06:00, UK time | Reads |
|---|---|---|
| Hetzner | Monday | Its own conversations about hexrepo, and the week's review comments |
| K3s | Thursday | The same, from its own conversations |

The days differ so that the second server sees what the first proposed. Neither can read the chats on your computer: for those, ask Claude there to improve the skills.

- **See, pause or run it:** open **Automations** in OpenHands. A deploy updates it but doesn't turn a paused one back on. If you delete it, the next deploy creates it again.
- **Cost:** it uses your Claude login, for up to 60 minutes a week on each server. The note about automated use in [step 8](#8-start-tasks-from-notion-optional) applies here too.
- **Change the day or instructions:** the days are in `infra/host/install.sh` and `scripts/k3s-deploy.sh`, and the instructions in `src/harness/weekly_review.py`. Then deploy.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Prepare this computer and list what is left to do |
| `make secret NAME=...` | Save the clipboard as a setting, without showing it |
| `make protect-main` | Make sure nothing reaches `main` without your approval |
| `make up` | Go from no server to a checked one |
| `make plan`, `make apply` | Show or make changes to the server, firewall and DNS |
| `make deploy` | Install or update everything on the server |
| `make verify` | Check the login, open ports and the agent's limits |
| `make claude-login`, `make claude-status` | Sign in to Claude on the server, or check the login |
| `make notion-check` | Test the Notion connection and list the To Do tasks |
| `make notion-resume`, `make notion-pause` | Start or stop taking tasks and replies from Notion |
| `make status`, `make logs`, `make ssh` | Look at the running server |
| `make destroy` | Delete everything `make up` created |
| `make check-canvas VERSION=...` | Look for the parts our App relies on in a new version of OpenHands |
| `make test`, `make lint` | Check this code. Needs Node, but no accounts |

Run `make deploy` after changing `.env.host` or anything in `apps`, `infra/agent`, `infra/host`, `infra/edge` or `src`. It restarts OpenHands, which interrupts running conversations.

To change `UI_HOST`, update the callback URL in Auth0 and run `make apply` first, because Terraform manages the DNS record.

## How it is kept safe

- Only ports 443 and 22 are open. SSH accepts your key only, with passwords and root login off.
- OpenHands runs as `agent`, which has no root access and its own rootless Docker.
- Login secrets and the GitHub App's key are in `/etc/harness`, which only root can read.
- The agent gets a GitHub token that lasts an hour and only covers `GITHUB_REPOSITORIES`. A root job renews it every 30 minutes.
- The Notion token is in `/etc/harness` too. The service that uses it has its own user, and the agent can't read its files.
- The server has no AWS credentials. Terraform uses your own AWS login, on your computer, to manage one DNS record.
- The Auth0 login is the only thing between the internet and OpenHands, so turn on two-step verification for every Google account in `ALLOWED_EMAIL`.

The agent does have internet access, and can read its own GitHub token and Claude login.

## When something goes wrong

| Problem | What to do |
|---|---|
| OpenHands doesn't show your conversations | The browser may be using OpenHands Cloud. In **Manage Backends**, remove the Cloud entry, then reload the page. That connects it to Local, which is this server. If it doesn't, log in from a private window |
| The page keeps saying **Updating or restarting** | OpenHands doesn't answer. Look at the last run of its workflow on GitHub, then run `make k3s-status` |
| `Sign in to AWS first` | Run `aws login` |
| SSH warns that the server's identity changed | If you have just rebuilt it, run `ssh-keygen -R <address>` |
| The browser warns about the certificate just after installing | Wait a minute, then run `make verify` |
| Login works, but the page says 403 | `ALLOWED_EMAIL` or `UI_HOST` is wrong. Fix it, then run `make deploy` |
| The agent stops answering | Run `make claude-status`. The login may have expired, or your plan's limit may be used up |
| A Notion task stays at To Do | Run `make notion-check`. If that works, tasks may be paused, or the daily limit reached |
| An approved pull request isn't merged | Its checks may still be running, something was pushed after you approved, or its task isn't In Review. If you commented "approve", also look at the answer below it, and at `kubectl logs -n openhands canvas-0 -c harness-helper` |
| The board can't tell what can be approved | Approve on GitHub, then look at `kubectl logs -n openhands deploy/board -c approver` |
| The agent can't push | Run `make logs` and look for `Kept the previous token` |
| **Agent tasks** says Notion isn't set up | Follow "To start tasks from Notion here" in [Run it on K3s](#run-it-on-k3s) |
| **Agent tasks** never appeared on Hetzner | Follow [step 8](#8-start-tasks-from-notion-optional). The deploy leaves it out until the Notion settings are saved |
| **Agent tasks** is missing from the menu | Turn on the App in **Customize > Apps**, or deploy again |
| The task board can't be reached | Run `make k3s-status` and look for the `board` pod. On Hetzner, run `make status` and `make logs`, and look for `task-board` |

## Where things are

| Path | Purpose |
|---|---|
| `apps/chat-extras` | Images, suggested replies, the **Changes** tab and **Log out** |
| `apps/task-board` | The task board's page |
| `infra/agent` | What Claude is told about replying in OpenHands |
| `infra/tf` | Server, firewall and DNS record |
| `infra/host` | Accounts, packages and services on the server |
| `infra/edge` | HTTPS and login |
| `infra/k3s/app` | Everything that runs on the cluster |
| `infra/k3s/tf` | DNS record for the cluster |
| `src/harness` | Settings check, GitHub token job, agent choice, Apps installer and weekly skills review |
| `src/harness_helper` | [The harness helper](#the-harness-helper) and the task board's API. [Pi Roam](../pi_roam/README.md) uses its rules too |
| `scripts` | What the `make` commands run |
