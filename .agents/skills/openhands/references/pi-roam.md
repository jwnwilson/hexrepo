# Pi Roam

[Pi Roam](https://github.com/earendil-works/pi/tree/main/apps/roam) is another way to run coding agents in a browser, here to compare with OpenHands. Everything is in `projects/pi_roam`, and its [README](../../../../projects/pi_roam/README.md) has the setup steps. Check whether it is deployed with `kubectl get namespace pi-roam`.

- It copies the OpenHands design on the cluster: the same login, guard, `kubectl`, rootless Docker and GitHub token job, in the namespace `pi-roam`. The same protections apply, and `tests/test_manifests.py` checks them.
- It reuses files from `projects/openhands`: `src/harness`, `src/harness_helper`, `infra/host`, `infra/k3s/tf` and `scripts`. Run `make lint` and `make test` in both projects if you change those.
- **Never show an owner link** (`/_pi-roam/sign-in/owner/...`). It signs in as the owner. Read logs with `make logs`, which hides them, not with `kubectl logs`.
- **The Auth0 login signs in the owner** (`plugin/sign-in.ts`). It trusts `X-Forwarded-Email`, but only from another machine, because the network policy lets only the login and the webhooks' filter reach the pod. Keep both, or the agent's containers could sign in as the owner.
- **Webhooks go round the login** through that filter, `infra/app/hooks.conf`. It passes on one path, with a list of headers, and never `X-Forwarded-Email`. Don't widen either. `make check-image` tries it in front of the real image.
- **Agents can't use the Automations plugin's tools** (`plugin/automation-gate.ts`), or one could start work that nobody asked for.
- **Agents can't start or resume a goal** (`plugin/goal-gate.ts`), or one could keep itself running and spend money.
- Install only `@earendil-works/pi-roam` from npm. The package called plain `pi-roam` is somebody else's.
- Its Claude key has a spending limit, and the agent can read it. Don't move it to a key without one.
- **Notion tasks have one set of rules**, in `projects/openhands/src/harness_helper`, for both tools. The plugin in `projects/pi_roam/plugin` only starts, messages, stops and reads sessions. Never put a status, limit, message, or Notion or GitHub call in TypeScript.
- **The server tells a task's owner** when it waits for them, in their Pi Roam inbox: `_notify` in `domain/task_runner.py` decides, `plugin/inbox.ts` delivers. See [its README](../../../../projects/pi_roam/README.md#messages-to-a-tasks-owner). Keep the "Done" of such a message from approving or starting anything.
- **Our plugin and the task rules aren't in the image.** They are config maps with fixed names, in `infra/app/code`, and `scripts/update-code.sh` loads them while Pi Roam runs. Add new files there. Never give those maps names that change, or mount them with `subPath`: the first restarts Pi Roam for each change, the second never updates.
- **Pi Roam doesn't start if its plugin fails to load.** A deploy brings back the old one, but don't rely on that. Run `make image` and `make check-image` after any change to it.
- **Dictation** uses somebody else's plugin and our own Whisper (`infra/app/whisper.yaml`). Whisper logs what it hears unless `--log-format` leaves out the message, so keep that. The image deletes the plugin's `worker.ts`, which would let agents send the sound elsewhere. Before you raise its commit, read what changed, and look for new tools for agents.
- The agent can read Pi Roam's Notion token, which the owner accepted. Its connection must only open the task board.
- **GitHub deploys after the merge**, without asking. It builds an image only for a part whose files changed: `ROAM_IMAGE` and `SANDBOX_IMAGE` in the workflow. Add a new file of the image to the right one. `make deploy` keeps the images that are running, unless you set `IMAGE_DIGEST` or `SANDBOX_IMAGE_DIGEST`.
- The owner runs `make secret`, `make apply`, `make login-link` and `make destroy`.
- **Friends work in sandboxes**, the pods `sandbox-0` and up. Read [Work with friends in sandboxes](../../../../projects/pi_roam/README.md#work-with-friends-in-sandboxes) before you change them.
- **A project that friends are in has This device and Agent to agent disabled, and friends are Participants.** An Editor could undo that. Its sessions, Notion tasks included, run only in sandboxes (`isSandboxOnly` in `plugin/sessions.ts`).
- A sandbox never gets the Claude key, the Notion settings, the login secrets or a Kubernetes login, and only its `github` container gets the App's key. Its agent's GitHub token only reads.
- **One session uses a sandbox at a time.** `plugin/worker.ts` asks before each tool of an agent, and `plugin/store.ts` decides. If it can't tell, nothing runs.
- **Only the owner can free a sandbox** (`free` in `plugin/sandboxes.ts`). It stops the session's agents first. If it can't, it frees nothing.
- **Cleaning never deletes a job's files at once.** It sets them aside for 7 days.
- **The owner sets the number and size in Pi Roam**, not in the repo. `manager` applies them, with a login that only reaches the sandboxes. Never give Pi Roam's pod that login. A deploy reads them from the ConfigMap `sandbox-settings`, and stops if it can't.
- Kubernetes doesn't restart the sandboxes after a change (`updateStrategy: OnDelete`), so `kubectl rollout status` doesn't work for them. `scripts/deploy.sh` restarts them itself.
- What a sandbox's agent is told is in `image/sandbox/AGENTS.md`.
- The owner runs `make sandbox-setup` and `make sandbox-key`.
