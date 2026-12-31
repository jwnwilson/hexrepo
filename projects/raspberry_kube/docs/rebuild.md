# Rebuild the cluster from scratch

From empty machines to the same cluster, with the same apps, tunnel and addresses. Everything runs from `projects/raspberry_kube` unless a step says otherwise. The [plan](rebuild-plan.md) has the reasons.

**The new cluster starts empty.** You lose the llm-api database, Temporal's history, the agents' conversations and any work they didn't push, aipet's players and chats, and monitoring history. Nothing outside the cluster changes: AWS, Auth0, the GitHub App and Notion stay as they are.

Every site is offline from step 2 until step 7, and the apps until step 9. Each command that asks first says what it will change, so read that before you answer.

## 1. Before you erase anything

Some secrets exist only on your computer, so this step can't be done later.

1. Install the tools: `brew install kubectl helm terraform jq uv gh awscli`, and Docker. Then sign in with `aws login`, `gh auth login`, and `docker login` if Docker asks.
2. Check that every secret can be found. Fix anything it lists before you go on:

   ```bash
   make secrets-check
   ```

3. Save these in a password manager. Git ignores them, and nothing else has a copy:
   - `projects/openhands/.env.k3s` and `projects/openhands/github-app.pem`. Also `approver-app.pem` beside them, if you approve work with a comment in Notion
   - `projects/pi_roam/.env.roam`. The `github-app.pem` beside it is only a link: in a new copy of the repo, `make setup` there creates it again
   - `projects/raspberry_kube/.env.edge` and `projects/raspberry_kube/infra/nodes/inventory.yaml`
   - `projects/openhands/.env.host` and `projects/openhands/infra/tf/terraform.tfstate`, even if the Hetzner server is gone. Step 12 uses them to make sure that it isn't taking tasks
4. In OpenHands and Pi Roam, push any work you want to keep.

## 2. Stop the old cluster

Skip this if it is already gone. Two clusters must never take the same Notion tasks or share the tunnel's server.

```bash
make -C ../openhands k3s-notion-pause
make -C ../pi_roam notion-pause
make temporal-down
```

Then disconnect its tunnel. **Every site goes offline**, and so does `kubectl` unless it [uses the home network](../README.md#change-the-controller):

```bash
kubectl scale deployment/frpc -n frp --replicas=0
```

To go back, use the home network, set that to `--replicas=1`, then run `make temporal-up`, and `k3s-notion-resume` and `notion-resume` in the same two folders.

## 3. Prepare the machines

1. Follow steps 1 to 4 of [Set up the nodes](../README.md#set-up-the-nodes). **Writing an SD card, or installing Debian, erases that machine.** Keep the same names, because the apps look for them.
2. A machine you installed again has a new key. If `ssh` refuses it, run `ssh-keygen -R <address>` and connect again.

## 4. Create the cluster

```bash
make nodes-apply
```

**From here on, use the new cluster in this terminal.** Run this again in every new one, or a command could change the wrong cluster:

```bash
export KUBECONFIG=~/.kube/new-cluster.yaml
kubectl get nodes
```

Every machine must say `Ready`.

## 5. Install the platform

Traefik, cert-manager, Rancher and monitoring. Nothing is public yet:

```bash
make platform-apply
```

- It refuses a cluster that has apps it didn't install.
- It is safe to run again, for example after an error or a new version.

## 6. Connect the tunnel

**To keep the server you have,** go to the last command. If Terraform didn't make that server, add `IP=<its address>`: DigitalOcean shows it.

**For a new server,** which costs money every month, follow step 1 of [Set it up](../README.md#set-it-up), then:

```bash
make edge-apply
make tunnel-server
```

If `edge-apply` says that a server already exists, or you want a second one, read [Replace the server](../README.md#look-after-it) first.

Then connect the cluster:

```bash
make tunnel-deploy INGRESS=traefik
```

## 7. Point DNS at the tunnel

Each command shows its plan and asks. With the server you had before, they should change nothing. **Stop if a plan changes anything other than DNS records.**

```bash
make dns-apply
make -C ../openhands k3s-apply
make -C ../pi_roam apply
```

The last two projects don't sign in to AWS by themselves:

```bash
eval "$(aws configure export-credentials --format env)"
make -C ../aipet tf-init tf-apply
make -C ../llm_training_service tf-init tf-apply
```

Rancher then gets its certificate, which takes a few minutes. Wait until this says `True`, and don't force a retry, because Let's Encrypt only allows five a week:

```bash
kubectl get certificate -n cattle-system
```

## 8. Let yourself and GitHub in

1. Copy Rancher's first password to the clipboard:

   ```bash
   kubectl get secret -n cattle-system bootstrap-secret -o go-template='{{.data.bootstrapPassword|base64decode}}' | pbcopy
   ```

2. Open `https://rancher.jwnwilson.co.uk`, sign in with it, and choose a new password.
3. Open the `local` cluster and choose **Download KubeConfig**. Check that the address in it is `https://rancher.jwnwilson.co.uk`.
4. Save it on GitHub. **Until you do, GitHub can't deploy anything:**

   ```bash
   base64 -i ~/Downloads/local.yaml | gh secret set KUBE_CONFIG --env production
   ```

5. Make it your own login too, and delete the download. The old cluster's login isn't needed any more:

   ```bash
   install -m 600 ~/Downloads/local.yaml ~/.kube/config.yaml && rm ~/Downloads/local.yaml
   ```

## 9. Install the apps

1. OpenHands and Pi Roam, and what their agents may do. The first download is about 3 GB:

   ```bash
   make apps-apply
   ```

2. llm-api and Temporal, without training on rented GPUs. It deploys without asking:

   ```bash
   gh workflow run llm_training_service.yaml --ref main -f skip_training=true
   ```

3. **When that has finished,** aipet's server, because it uses a login that llm-api's deploy creates:

   ```bash
   gh workflow run aipet.yaml --ref main
   ```

4. Put llm-api's three standard training settings back:

   ```bash
   kubectl exec -n default deployment/llm-api -- python -m interactors.cli.db.seed_models
   ```

## 10. Sign in

1. Connect OpenHands to your Claude account, then open `https://agents.jwnwilson.co.uk`:

   ```bash
   make -C ../openhands k3s-claude-login
   ```

2. Open `https://roam.jwnwilson.co.uk`. Pi Roam uses an API key that it already has. Choose a default model for new sessions, or every Notion task ends as Blocked.

## 11. Check everything

```bash
make cluster-verify
```

It checks the nodes, the apps, the certificates, every site from outside, and what both agents may do. **Every line must say `ok`.** It is safe to run again: the only thing it creates is a small test pod, which it deletes.

Then try what it can't: start a conversation in OpenHands and one in Pi Roam, and sign in to Temporal, llm-api and the aipet game.

## 12. Take Notion tasks again

Only once the old cluster is off for good:

```bash
make -C ../openhands k3s-notion-resume
make -C ../pi_roam notion-resume
```

## If something goes wrong

Every step can be run again.

| Problem | Do |
|---|---|
| `platform-apply` says that something isn't ready in time | Run it again. The first downloads are slow |
| A node can't join, or `nodes-apply` stops after 10 minutes | Check that the machine reaches the control plane, then run it again. It carries on |
| `nodes-apply` refuses a machine | It still has the old K3s. Install a fresh operating system |
| `edge-apply` or `dns-apply` says to sign in | `aws login` |
| The tunnel doesn't connect | `make tunnel-status`. The old cluster may still be connected: see step 2 |
| A certificate stays `False` | Check that its address points at the tunnel's server. Then wait an hour: cert-manager tries again by itself |
| GitHub's deploy can't sign in | Do step 8 again. The login may be the old cluster's |
| `ImagePullBackOff` on llm-api or aipet | llm-api's deploy must finish before aipet's |
