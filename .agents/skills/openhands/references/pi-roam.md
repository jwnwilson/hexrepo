# Pi Roam

[Pi Roam](https://github.com/earendil-works/pi/tree/main/apps/roam) is another way to run coding agents in a browser, here to compare with OpenHands. Everything is in `projects/pi_roam`, and its [README](../../../../projects/pi_roam/README.md) has the setup steps. Check whether it is deployed with `kubectl get namespace pi-roam`.

- It copies the OpenHands design on the cluster: the same login, guard, `kubectl`, rootless Docker and GitHub token job, in the namespace `pi-roam`. The same protections apply, and `tests/test_manifests.py` checks them.
- It reuses files from `projects/openhands`: `src/harness`, `src/notion_station`, `infra/host`, `infra/k3s/tf` and `scripts`. Run `make lint` and `make test` in both projects if you change those.
- **Never show an owner link** (`/_pi-roam/sign-in/owner/...`). It signs in as the owner. Read logs with `make logs`, which hides them, not with `kubectl logs`.
- **The Auth0 login signs in the owner** (`plugin/sign-in.ts`). It trusts `X-Forwarded-Email`, but only from another machine, because the network policy lets nothing but the login reach the pod. Keep both, or the agent's containers could sign in as the owner.
- Install only `@earendil-works/pi-roam` from npm. The package called plain `pi-roam` is somebody else's.
- Its Claude key has a spending limit, and the agent can read it. Don't move it to a key without one.
- **Notion tasks have one set of rules**, in `projects/openhands/src/notion_station`, for both tools. The plugin in `projects/pi_roam/plugin` only starts, messages, stops and reads sessions. Never put a status, limit, message, or Notion or GitHub call in TypeScript.
- **Pi Roam doesn't start if its plugin fails to load.** Run `make image` and `make check-image` after any change to it.
- The agent can read Pi Roam's Notion token, which the owner accepted. Its connection must only open the task board.
- **A new image takes two pull requests.** GitHub publishes the image after the first one merges. The second pins its digest in `infra/app/kustomization.yaml`. Don't deploy before the second one merges: `make deploy` only checks that there is a digest, so it would deploy the old image without an error.
- The owner runs `make secret`, `make apply`, `make login-link` and `make destroy`.
