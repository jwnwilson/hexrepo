---
name: openhands
description: Use when working in projects/openhands or projects/pi_roam, or on the self-hosted OpenHands (Agent Canvas) or Pi Roam servers - deploying, verifying, upgrading, extending the chat, access and login, Auth0 or GitHub App settings, Notion tasks, or symptoms such as canvas-0 stuck at Init, a 403 after login, or an agent that stops answering or can't push.
---

# OpenHands

[OpenHands](https://github.com/OpenHands/OpenHands) runs coding agents in a browser. Its [README](../../../projects/openhands/README.md) has the full setup, every command and more troubleshooting.

- **Working on Pi Roam?** Read [pi-roam.md](references/pi-roam.md) as well as this page.
- **Touching the cluster?** Use the `k3s` skill too. Its rules apply.
- **Running inside OpenHands?** You can't deploy. With `kubectl` you can read the cluster, and run things in `agent-work`: see the `k3s` skill. Open a pull request for the owner to deploy.

## Two separate installs

**The home cluster is the main one.** The Hetzner server was deleted on 2026-12-31. Its code is kept so that the owner can create it again, so don't make anything depend on it. They share only the Auth0 application and the GitHub App.

| | Hetzner server | Home cluster |
|---|---|---|
| Address | `agents-vm.jwnwilson.co.uk` | `agents.jwnwilson.co.uk` |
| Defined in | `infra/tf`, `infra/host`, `infra/edge` | `infra/k3s/tf`, `infra/k3s/app` |
| Settings | `.env.host` | `.env.k3s` |
| Commands | `make deploy`, `make verify` | `make k3s-deploy`, `make k3s-verify` |

Shared code: `src/harness_helper` (the jobs around the agents, such as Notion tasks and approvals, and the task board's rules and API), `src/harness` (settings, GitHub token, agent choice, weekly skills review), `apps/chat-extras` (chat images and replies), `apps/task-board` (the board's page, in OpenHands and Pi Roam, built from its `src` with `npm run build`).

On the cluster, all in the `openhands` namespace:

```
Browser -> tunnel -> ingress-nginx -> login (oauth2-proxy and Auth0) -> canvas-0 (OpenHands) -> Claude Code
                                                                      -> board (/board-api/) -> Notion
                                         harness-helper -> Notion, GitHub and canvas-0
                                                    Pi Roam's board, and that board -> approver -> GitHub
```

| Container in `canvas-0` | Purpose |
|---|---|
| `guard` | Runs first. Holds the pod back until the network block works |
| `kubectl` | Runs second. Gives the agent `kubectl`, from a copy on the disk or a download, and checks it each time |
| `canvas` | OpenHands, the agent itself, and the sandboxes it starts on ports 8101 to 8103 |
| `docker` | Rootless Docker for the agent's builds and tests |
| `github-token` | Holds the GitHub App's key, and gives the agent a token that lasts an hour |

The pod `harness-helper` does [each job](#add-logic-to-the-harness-helper) every 30 seconds. It holds the Notion token and the key that records approvals, and has a `github-token` of its own. There must never be two: see `scripts/k3s-deploy.sh` before you change how it starts.

**Most changes don't restart OpenHands.** Only a change to the pod in `canvas.yaml`, to a config map it mounts (`src/harness` included) or to a secret does. Don't mount the pages or the helper's code there again: the deploy sends the pages into the running pod.

The **Approve** button of both boards asks the container `approver`, beside the board, which approves on GitHub at once with a second GitHub App (`domain/approval_desk.py`). The harness helper does the same for an "approve" comment on tasks In Review, for Pi Roam's too. The agents never get that comment. Any other comment goes to the agent. It keeps its records in folders called `notion-station`, its old name. Don't rename them: they hold the on switch.

## Keep these protections

The agent runs code it wrote itself, so these limit what a mistake or a malicious instruction can do. If one is in the way, explain the problem to the owner. Don't weaken it to make something work.

- `hostUsers: false` stays on the `canvas` pod. The `docker` container is privileged, which is only safe with it.
- No container in that pod runs as root. Only `canvas` gets a Kubernetes login, as the service account `agent`.
- That account only reads, and never secrets or `pi-roam`, except in `agent-work`, where it may run things within limits. The deploy stops if it finds that the agent could take over the cluster. What it may do is in `projects/raspberry_kube/infra/agent-access`, and `tests/test_agent_access.py` checks it.
- The GitHub App's key and the login secrets are never mounted in `canvas` or `docker`. The Notion settings and the key that approves aren't in that pod at all.
- The network policies block the home network and other pods. The one exception is the Kubernetes API's own port.
- The sandboxes' login (`sandbox.yaml`) reaches only ports 8101 to 8103, never OpenHands, and has its own cookie secret.
- `OH_SESSION_API_KEYS_0` stays set. Without it, OpenHands' API answers without a key.
- OpenHands' page holds that key, so only the login may load it, and the harness helper, which has the key anyway. No agent may run in the helper's pod. `infra/k3s/app/dockerd.sh` blocks the agent's containers from it before Docker starts.
- Images are pinned by version and digest.
- The agent has no rights on GitHub to approve or merge its own pull requests. The harness helper merges one only after an approval of that exact commit, on GitHub, on a task board or by commenting "approve" on the task in Notion.
- Only the containers `harness-helper` and `approver` get the key that approves on GitHub (`approver-key`). The first trusts comments from the owner's Notion user, and those that a task board signed with the owner's name. The second trusts the two boards, so only they can reach it: OpenHands' agents can't, but Pi Roam's share a pod with its board and can. So an agent can fake an approval. The owner accepted that on 2026-12-31, so don't loosen it further, and never write such a comment or ask `approver` yourself. Both run plain code: never let an agent or a model decide an approval.

`tests/test_k3s_manifests.py` checks most of these. If one fails, fix the manifest, not the test.

## Add logic to the harness helper

Anything that should happen by itself around the agents goes in `src/harness_helper`, not in a new pod, service or timer. Its layers are those of the `hexrepo-architecture` skill, and `tests/test_helper_layers.py` checks them.

1. Write the rules in `domain`, with stand-ins for `domain/interfaces.py` in the tests.
2. If it talks to something new, add a module in `adaptor`.
3. Add one entry to `jobs` in `interactor/openhands.py`. Each pass is a new process, so keep what it must remember with an adaptor in `files.py`. A job must be safe to run again after it failed halfway.
4. Add each new file to `infra/k3s/app/kustomization.yaml`, and to Pi Roam's `infra/app/code/kustomization.yaml`. A test names the ones you forget.

**Tasks have an owner**, in Notion's optional **Owner** column: whoever should answer and review. Without one, it is the repository's owner. An agent whose task goes to Blocked or In Review tells them by [ending its turn](../code-workflow/SKILL.md#tell-the-tasks-owner). After 1, 3 and 7 days without an answer, the helper starts a turn to look again (`domain/waiting.py`), at most once for each.

A task gets the link to its agent's pull request from the helper, as soon as there is one on the task's branch, drafts included. Keep that in code: agents forget, and OpenHands' agents can't write to Notion.

An agent drops a task by ending its message with `<!-- task: closed -->`, and `domain/closing.py` does the rest: the status Closed, and closing the pull request on the task's own branch. It never counts in the first turn of a task, so that an agent can't drop a new one. Don't give agents rights on Notion or GitHub for this.

Pi Roam has no job loop of its own: `interactor/pi_roam.py` only runs its tasks, because its agent can read everything in its pod. Jobs with a secret belong in OpenHands' helper.

## Change it

1. **Check whether both installs need the change.** They are configured in different files.
2. Run these from `projects/openhands`. They need no accounts and don't touch a server:
   ```bash
   make lint
   make test
   kubectl kustomize --load-restrictor LoadRestrictionsNone infra/k3s/app
   ```
3. If you changed `src/harness`, `src/harness_helper`, `apps/task-board`, `infra/host`, `infra/k3s` or `scripts`, run `make lint` and `make test` in `projects/pi_roam` too. It reuses them.
4. After the merge, GitHub deploys to the home cluster and verifies it, without asking. Anything the owner must do first, such as a new setting, has to happen before the merge. Hetzner is deployed by hand: with the owner's approval, deploy from an updated `main`, then verify, which interrupts running conversations. If you add a file or folder that runs on the cluster, `tests/test_deploy_workflows.py` checks that a change to it starts a deploy.
5. `verify` checks the login redirect and OpenHands itself, but doesn't sign in. Ask the owner to sign in and open a conversation before you say it works. If `verify` fails straight after a deploy, OpenHands may still be starting, so run it again.

**Extend OpenHands, don't fork it.** Use an OpenHands App like `apps/chat-extras`, so a new release stays a version change. The one exception is `src/harness/claude_fork.py`, which changes how the server forks a conversation, because an App can't. Remove it when OpenHands gives each fork its own Claude session.

**Upgrade OpenHands:** run `make check-canvas VERSION=...`, then change the version in both `infra/host/install.sh` and `infra/k3s/app/kustomization.yaml` (with the digest of the multi-platform index). Check that the path in the Makefile's `K3S_CLAUDE` still exists in the new image. After the deploy, check one conversation by hand.

**Settings are secrets.** `make secret NAME=...` saves the clipboard to `.env.host` without showing it. For the home cluster, use `ENV_FILE=.env.k3s make secret NAME=...`, or you overwrite the Hetzner value. Never print the `.env` files or `github-app.pem`, or take screenshots of pages that show keys.

**Only the owner runs these**, because they need a sign-in, start billing or delete data: `make up`, `make apply`, `make k3s-apply`, `make claude-login`, `make k3s-claude-login`, `make destroy`, `make k3s-destroy`.

## When something goes wrong

Start with `make k3s-status` and `make k3s-logs`, or `make status` and `make logs` for Hetzner.

| Problem | Likely cause |
|---|---|
| `canvas-0` stays at `Init:0/2` | `guard` waits until GitHub answers and the home network doesn't. Check `kubectl get networkpolicy -n openhands`, then the internet and DNS. It retries by itself |
| `canvas-0` stays at `Init:1/2` | It has no copy of this version of `kubectl`, and can't download it from `dl.k8s.io`. Run `kubectl logs -n openhands canvas-0 -c kubectl`. It retries by itself |
| `canvas-0` stays `Pending` | `desktop-worker-01` is off or full |
| 403 after a successful login | `ALLOWED_EMAIL` or `UI_HOST` is wrong. OpenHands also refuses host names missing from `OH_ALLOWED_HOSTS`, which comes from `UI_HOST` |
| The agent stops answering | The Claude login expired, or the plan's limit is used up. Run `make k3s-claude-status` or `make claude-status` |
| **Branch from here** says that forking is off | OpenHands was upgraded. See "Fork a conversation" in the README |
| The **Approve** button is missing | The board says why. `kubectl logs -n openhands deploy/board -c approver` has the rest |
| "approve" in Notion does nothing | Read the answer below the comment, then `kubectl logs -n openhands deploy/harness-helper -c harness-helper`. It must be the last comment, only that word, on a task In Review |
| The agent can't push | Look for `Kept the previous token` in the logs |
| Conversations are missing | The browser may be on OpenHands Cloud. Remove it in **Manage Backends** |
| A Notion task stays at To Do | Run `make k3s-notion-check`, or `make notion-check` for Hetzner. Tasks may be paused, or the daily limit reached |
| **Agent tasks** is missing or can't be reached | The App is off in **Customize > Apps**, or the `board` pod isn't running: `kubectl get pods -n openhands`. On Hetzner: `make status`, and look for `task-board` |
| The browser warns about the certificate | `kubectl get certificate,order -n openhands`. Don't force a retry: see the `k3s` skill |
| The address doesn't load | The tunnel, home broadband or DNS. Check whether other addresses on the cluster load |
