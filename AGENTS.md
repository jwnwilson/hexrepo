# Instructions for agents

How to work with the home Kubernetes cluster, and how OpenHands is set up. For the repo itself, start with [README.md](README.md).

This repo is public. Never commit secrets, private IP addresses, email addresses, or where a leaked key was found.

## First, work out where you are running

| You are | Cluster access |
|---|---|
| On the owner's computer, for example Claude Code | `kubectl` works. Follow the rules below |
| Inside OpenHands, on Hetzner or K3s | None, on purpose. Change files and open a pull request. The owner deploys it |

If you are inside OpenHands, don't look for credentials or a way round the network block. If a task needs the cluster, say so in the pull request.

## The cluster

K3s on machines at the owner's home, managed with Rancher. The `kubectl` context is called `local`.

| Node | Type | Use |
|---|---|---|
| `raspberrypimaster` | arm64 | Control plane. Tainted `node-role.kubernetes.io/control-plane` |
| `rasp-worker-01` to `03` | arm64, 8 GB | General use. Pods land here by default |
| `rasp-worker-16gb-05` | arm64, 16 GB | Model training and inference. Tainted `dedicated=inference` |
| `desktop-worker-01` | amd64, 16 GB | The only x86 node, meant for OpenHands. Tainted `arch=amd64` |

- **Images must support arm64**, unless the pod is meant for `desktop-worker-01`. That needs both a toleration and a node selector: copy them from [canvas.yaml](projects/openhands/infra/k3s/app/canvas.yaml).
- **Traffic from the internet** goes through an inlets tunnel to `ingress-nginx`. Use the ingress class `nginx`. Traefik and ngrok are also installed, but no app uses them.
- **HTTPS certificates** come from cert-manager, using the ClusterIssuer `letsencrypt`.
- **DNS** is in Route 53. A new address needs a record pointing to the tunnel's address:
  `kubectl get tunnel -n default ingress-nginx-controller-tunnel -o jsonpath='{.status.hostIP}'`
- **Storage** is `local-path`: a folder on one node's disk. It has no copies or backups, and the pod can only run on that node. Deleting a claim deletes its data.
- **Private images** are in AWS ECR. In the `default` namespace, use the pull secret `ecr-credentials`, which the `ecr-cred-refresh` job renews.

### The repo doesn't describe everything that is running

Most live apps are in the `default` namespace, and many have no manifests here. The ones in `projects/aipet_be/infra/kubernetes` don't match what is live. Look at the cluster before you change an app, and don't apply old manifests over it.

### Rules

1. Reading is fine: `get`, `describe`, `logs`, `top`, `diff`.
2. **Ask the owner before changing anything on the cluster, DNS or Auth0.** Say what will change. This includes `apply`, `delete`, `scale`, `rollout restart`, `helm` and `terraform apply`.
3. Check the context first with `kubectl config current-context`.
4. Never print secrets. Don't run `kubectl get secret -o yaml` or `kubectl config view --raw`, or show the contents of `.env` files.
5. Never delete a namespace, StatefulSet or volume claim to fix a problem. The data can't be recovered.
6. Leave `cattle-*`, `fleet-*`, `kube-system`, `cert-manager` and the ingress and tunnel in `default` alone. Every app depends on them.
7. Put a new app in its own namespace, with resource limits, and network policies that deny by default.
8. Change files in the repo and deploy from them. Don't use `kubectl edit` or `kubectl patch`, because the next deploy would undo it.
9. To test on the cluster, use a temporary namespace, and delete only what you created.

To check manifests without changing the cluster:

```bash
kubectl diff -f <file>
kubectl apply --dry-run=server -f <file>
```

If `kubectl` asks for credentials, the Rancher token has expired. The owner has to renew it: see [raspberry_kube](projects/raspberry_kube/README.md), which also covers adding nodes and pausing Temporal.

## Checks on pull requests

- Every workflow except the secret scan runs only when files it covers change. For backend projects, libraries and Terraform, `tools/ci/changed_targets.py` then picks which ones to test.
- Jobs that use AWS or other secrets need the `production` environment, which waits for the owner's approval. Limit them to `main`, so a pull request never waits.
- To add a backend project, add it to `PROJECTS` in `tools/ci/changed_targets.py` and to `paths` in `be_projects.yaml`.

## OpenHands

[OpenHands](https://github.com/OpenHands/OpenHands) runs coding agents in a browser. Everything about it is in [projects/openhands](projects/openhands), and its [README](projects/openhands/README.md) has the full setup steps.

There are two separate installs, which share only the Auth0 application and the GitHub App:

| | Hetzner server | Home cluster |
|---|---|---|
| Address | `agents.jwnwilson.co.uk` | `agents-k3s.jwnwilson.co.uk` |
| Defined in | `infra/tf`, `infra/host`, `infra/edge` | `infra/k3s/tf`, `infra/k3s/app` |
| Settings | `.env.host` | `.env.k3s` |
| Commands | `make deploy`, `make verify` | `make k3s-deploy`, `make k3s-verify` |

The home cluster install is live in the namespace `openhands`.

### On the cluster

```
Browser -> tunnel -> ingress-nginx -> login (oauth2-proxy and Auth0) -> canvas (OpenHands) -> Claude Code
```

Everything is in the `openhands` namespace. `login` runs on a Raspberry Pi, and the pod `canvas-0` runs on `desktop-worker-01`:

| Container in `canvas-0` | Purpose |
|---|---|
| `guard` | Runs first. Holds the pod back until the network block works |
| `canvas` | OpenHands, and the agent itself |
| `docker` | Rootless Docker for the agent's builds and tests |
| `github-token` | Holds the GitHub App's key, and gives the agent a token that lasts an hour |

### Keep these protections

The agent runs code it wrote itself, so these limit what a mistake or a malicious instruction can do. Don't weaken one to make something work. Explain the problem to the owner instead.

- `hostUsers: false` stays on the `canvas` pod. The `docker` container is privileged, which is only safe with it.
- No container in that pod runs as root, or gets a Kubernetes service account token.
- The GitHub App's key and the login secrets are never mounted in `canvas` or `docker`.
- The network policies block the home network, other pods and the Kubernetes API.
- `OH_SESSION_API_KEYS_0` stays set. Without it, OpenHands' API answers without a key.
- Images are pinned by version and digest.
- The agent can't approve or merge its own pull requests.

`tests/test_k3s_manifests.py` checks most of these. If one fails, fix the manifest, not the test.

### Changing it

Run these from `projects/openhands`. They need no accounts and don't touch the cluster:

```bash
make lint
make test
kubectl kustomize --load-restrictor LoadRestrictionsNone infra/k3s/app
```

After the change is merged, and with the owner's approval, run `make k3s-deploy` and then `make k3s-verify`. A deploy that changes `canvas` restarts it, which interrupts running conversations.

These are the owner's to run, because they need a sign-in or delete data: `make k3s-claude-login`, `make k3s-destroy`, `make claude-login`, `make destroy`.

### When something goes wrong

Start with `make k3s-status` and `make k3s-logs`.

| Problem | Likely cause |
|---|---|
| `canvas-0` stays at `Init:0/1` | `guard` can't confirm the network block. Check `kubectl get networkpolicy -n openhands` |
| `canvas-0` stays `Pending` | `desktop-worker-01` is off or full |
| The agent stops answering | The Claude login expired, or the plan's limit is used up. Run `make k3s-claude-status` |
| The agent can't push | Look for `Kept the previous token` in the logs |
| The browser warns about the certificate | `kubectl get certificate,order -n openhands`. See the README before you force a retry, because Let's Encrypt limits them |
| The address doesn't load | The tunnel, home broadband or DNS record. Check whether other addresses on the cluster load |

## Pi Roam

[Pi Roam](https://github.com/earendil-works/pi/tree/main/apps/roam) is another way to run coding agents in a browser, here to compare with OpenHands. Everything about it is in [projects/pi_roam](projects/pi_roam), and its [README](projects/pi_roam/README.md) has the setup steps. Check whether it is deployed with `kubectl get namespace pi-roam`.

- It copies the OpenHands design on the cluster: the same login, guard, rootless Docker and GitHub token job, in the namespace `pi-roam`. [The same protections](#keep-these-protections) apply, and `tests/test_manifests.py` checks them.
- It reuses files from `projects/openhands`: `src/harness`, `infra/host`, `infra/k3s/tf` and `scripts`. Run `make lint` and `make test` in both projects if you change those.
- **Never show an owner link** (`/_pi-roam/sign-in/owner/...`). It signs in as the owner. Read logs with `make logs`, which hides them, not with `kubectl logs`.
- Install only `@earendil-works/pi-roam` from npm. The package called plain `pi-roam` is somebody else's.
- Its Claude key has a spending limit, and the agent can read it. Don't move it to a key without one.
- These are the owner's to run: `make secret`, `make login-link`, `make destroy`.

## Careful with Docker on the owner's computer

In `aipet_be`, `fastapi_admin` and `job_finder_9000`, `make db` and `make down` stop and remove **every** Docker container on the computer, not only the project's. So does anything that runs them, such as `make test` and `make run`. Ask first.
