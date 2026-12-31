# Plan: rebuild the cluster from scratch

**Goal:** starting from empty machines, a few `make` commands create a fresh cluster with the same apps, a DigitalOcean droplet and the frp tunnel.

**Status:** everything is written, and the steps are in [the guide](rebuild.md). It was rehearsed in Docker up to the tunnel, with made-up secrets after that: see phase 4. Checked against the live cluster on 30 December 2026.

**The new cluster starts empty.** The owner decided not to back up data. A rebuild loses the llm-api database, Temporal's history, the agents' conversations and any work they didn't push, and monitoring history.

AWS (images, buckets, the DNS zone), Auth0, the GitHub App and Notion are outside the cluster, so they stay as they are.

## What is missing today

| Piece | Now | Gap |
|---|---|---|
| Droplet and firewall | Created by hand | Not in Terraform |
| frp | `make tunnel-server`, `make tunnel-deploy` | None |
| DNS | Terraform | `rancher` isn't in it. The state for OpenHands and Pi Roam is only on the owner's computer |
| Nodes and K3s | Manual steps in the README | No version, labels, taints or scripts |
| cert-manager, Rancher, monitoring | Installed by hand | Settings for two of them, but no versions or commands |
| Traefik | `make traefik-deploy` | Needs the IngressClass `nginx`, which only ingress-nginx creates today |
| llm-api, Temporal, the aipet server | GitHub Actions | Fails on an empty cluster: see phase 3 |
| OpenHands, Pi Roam | `make k3s-deploy`, `make deploy` | None. The Claude sign-ins are by hand |

ingress-nginx isn't rebuilt. Traefik replaces it.

## Commands

All in `projects/raspberry_kube`, in the order to run them:

| Command | Does |
|---|---|
| `make secrets-check` | Lists every secret the rebuild needs, and which are missing. Never shows a value |
| `make edge-apply` | Creates the droplet and its firewall |
| `make tunnel-server` | Installs frp on the droplet |
| `make nodes-apply` | Prepares every node, installs K3s, and sets labels and taints |
| `make platform-apply` | Traefik, cert-manager, the certificate issuer, Rancher, monitoring |
| `make tunnel-deploy INGRESS=traefik` | Connects the cluster to the droplet. Nothing is public before this |
| `make dns-apply`, and each project's own | Points DNS at the tunnel, once it is connected |
| `make apps-apply` | OpenHands and Pi Roam, their access to the cluster, then starts the GitHub deploys of the other apps |
| `make cluster-verify` | Checks nodes, pods, certificates, sites and both agents |

They stay separate, so a person looks at each result before the next. Those that change the cluster, the nodes, DNS or DigitalOcean say what they will change, and ask first. `tunnel-server` doesn't ask. `nodes-apply` and `platform-apply` refuse to run on the current cluster.

## Phases

### 1. Droplet and DNS (Terraform)

- Create `infra/tf/edge`: droplet (Ubuntu 24.04, smallest x86 size), SSH key, and a firewall that allows ports 22, 80, 443 and 7000. State goes in the S3 bucket the other projects use.
- Import the live droplet, and its firewall if it has one, so nothing is replaced.
- Add `rancher` to `infra/tf/aws/dns`, and import it.
- `tunnel-server` and `tunnel-deploy` take the new server's address from Terraform. DNS keeps taking it from the connected tunnel, so it moves only after `tunnel-deploy` succeeds.
- Move the state of `openhands/infra/k3s/tf` and `pi_roam/infra/tf` to S3.
- Add `edge-plan`, `edge-apply` and a Terraform test.

**Done when** every plan says "No changes" against what is live, except for adding the firewall if there wasn't one.

### 2. Nodes (Ansible)

Terraform is a poor fit for machines that already exist. Ansible can run again safely.

- Each node was read over SSH. What they need beyond K3s: memory limits switched on for the Raspberry Pis, sleep switched off for the desktop, and a network setting on the control plane, which has both cable and Wi-Fi. `desktop-worker-01` needs nothing extra for Docker.
- Create `infra/nodes`: a playbook and an example inventory. The real inventory has private addresses, so git ignores it.
- Pin K3s, with the bundled Traefik turned off.
- Set these, which exist only on the cluster today:

| Node | Taint | Label |
|---|---|---|
| `raspberrypimaster` | `node-role.kubernetes.io/control-plane:NoSchedule` | |
| `rasp-worker-16gb-05` | `dedicated=inference:NoSchedule` | `dedicated=inference`, `node-type=llm-api` |
| `rasp-worker-03` | | `node-type=llm-api` |
| `desktop-worker-01` | `arch=amd64:NoSchedule` | |

- Save K3s' own login on the owner's computer. The usual one goes through Rancher, which doesn't exist yet.
- The first four Raspberry Pis restart together at 4am every night, which takes every site down for a few minutes. The example keeps that. Remove `restart_every_night` to stop it.
- `nodes-apply` refuses a machine whose K3s it didn't install.

**Done when** the playbook builds a working cluster on throwaway machines, and a dry run on the live nodes shows only differences we expect.

### 3. Platform and apps (Kubernetes)

- Create `infra/platform`: one file of pinned versions, and one values file per chart. Move the files from `llm_training_service/infra/k3s/cluster` here.
- Add the IngressClass `nginx` to `infra/traefik`. Step 6 of the [Traefik plan](traefik-plan.md) needs it too.
- Keep one ClusterIssuer, and delete the old issuer files and `infra/ecr-cronjob.yaml`.
- Fix what stops a first deploy:
  - The workflows look up the running apps before they deploy, which fails on an empty cluster.
  - Private images need the login `ecr-credentials`, which a job creates only every six hours. Run it once, straight after its secret exists.
  - llm-api's deploy also trains models on rented GPUs. Make that optional.
- Leave out what nothing uses: `aipet-kube`, `aipet-llm`, `data-aipet-db-0`, ngrok and the old dashboard files.

**Secrets**, checked by `secrets-check`:

| Secret | Comes from |
|---|---|
| llm-api, aipet server | GitHub's `production` environment, written by each deploy |
| OpenHands, Pi Roam | `.env.k3s`, `.env.roam` and `github-app.pem` on the owner's computer |
| frp | Created again on the new droplet |
| Rancher's first password | Created again |
| `temporal-ui-auth` | **Only in the cluster.** Copy it to GitHub now, and let the deploy write it |

The files on the owner's computer have no other copy. Keep them in a password manager, or they must be made again by hand in Auth0, GitHub and Notion.

**Done when** the platform and the apps' manifests start on the virtual machines.

### 4. Runbook and rehearsal

Write `docs/rebuild.md` with the commands above, plus the steps that stay manual:

1. Before: turn off the old cluster's tunnel, Notion services and Temporal workers, so two clusters never do the same work.
2. Write the SD cards, and install Debian on the desktop.
3. After `platform-apply`: save Rancher's new login as `KUBE_CONFIG` on GitHub. Without it no workflow can deploy.
4. After `apps-apply`: start the GitHub deploys of llm-api and aipet, sign in to Claude in OpenHands, and choose a model in Pi Roam, which uses an API key.

Rehearse it on virtual machines, with test certificates, no public DNS and made-up secrets.

**Done when** the rehearsal works from the runbook alone, with every fix put back into the repo. It can't prove the real droplet, DNS, ARM hardware or sign-ins.

**Rehearsed on 31 December 2026**, on three machines and a server in Docker:

| Steps | Result |
|---|---|
| 4, 5 and 6: nodes, platform, tunnel | Worked first time, from empty machines, after fixing what earlier rehearsals found. A visitor reached Rancher through the tunnel |
| 9: apps | Everything is created in the right order. The apps can't start with made-up secrets |
| 7, 8, 10 and 12: DNS, Rancher's login, sign-ins, Notion | Not tried: they need the real accounts |

## Versions

A copy of today's versions would be out of date on its first day: K3s 1.33 stopped getting security updates in June 2026, and cert-manager is 1.8.0, from 2022. The new cluster gets supported versions, chosen together because each Rancher release only supports certain Kubernetes versions. Upgrading the current cluster is separate work.

## Decisions for the owner

| Question | Suggested |
|---|---|
| Keep Rancher? | Yes. `kubectl` and GitHub's deploys go through it |
| Keep monitoring? | Yes, as now |
| Newer versions, or exactly today's? | Newer |
