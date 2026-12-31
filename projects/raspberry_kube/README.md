# Raspberry PI Kubernetes

## Set up the nodes

[Ansible](infra/nodes) turns fresh machines into a K3s cluster. The [plan](docs/rebuild-plan.md) shows what comes before and after.

1. On each Raspberry Pi, write **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager. In its settings, choose a name, a username, Wi-Fi if you need it, and SSH with your public key. On an x86 machine, install Debian with only the SSH server, add your user to `sudo`, then run `ssh-copy-id <user>@<address>`.
2. Copy `infra/nodes/inventory.example.yaml` to `infra/nodes/inventory.yaml` and fill in your machines. Git ignores the copy, because it has private addresses.
3. If a machine asks for a password before admin commands, save it in the Mac's Keychain. The example shows how.
4. Connect once to each machine with `ssh`, and accept its key.
5. Run:

   ```bash
   make nodes-apply
   ```

6. Use the new cluster. Its login is a file of its own, so your usual one is never replaced:

   ```bash
   KUBECONFIG=~/.kube/new-cluster.yaml kubectl get nodes
   ```

| To | Do |
|---|---|
| See what would change, without changing it | `make nodes-check` |
| Test the files in Docker, without a real node | `make nodes-test` |
| Add a worker | Add it to `inventory.yaml`, then `make nodes-apply` |
| Upgrade K3s | Change the version and checksum in `infra/nodes/group_vars/cluster.yaml`, one minor version at a time, then `make nodes-apply`. It does the control plane first |

- **It refuses a machine that already has K3s, unless it installed that itself.** So it can't break the cluster that was set up by hand. To rebuild such a machine, install a fresh operating system first.
- Labels and taints only apply when a node first joins. Change them later with `kubectl`.
- It never touches disks.

## Rebuild the platform

This installs what every app needs, on a cluster that `make nodes-apply` made: Traefik, cert-manager, Rancher and monitoring. The versions are in [versions.env](infra/platform/versions.env), and each one's settings are beside it.

1. Install it. You need `helm`, and `projects/openhands/.env.k3s` with your email address for Let's Encrypt:

   ```bash
   make platform-apply
   ```

2. Copy Rancher's first password to the clipboard:

   ```bash
   KUBECONFIG=~/.kube/new-cluster.yaml kubectl get secret -n cattle-system bootstrap-secret -o go-template='{{.data.bootstrapPassword|base64decode}}' | pbcopy
   ```

3. Connect the [tunnel](#ingress---frp). **If the old cluster still uses this server, disconnect it first.** Then point DNS at the tunnel, so the certificates can be made:

   ```bash
   KUBECONFIG=~/.kube/new-cluster.yaml make tunnel-deploy INGRESS=traefik
   ```

- It uses the new cluster's own login, never your usual one, and **refuses a cluster that already has apps** it didn't install.
- It is safe to run again, for example after you change a version.
- `make platform-test` installs all of it in Docker, on an empty cluster, and checks that a visitor reaches Rancher.

## Ingress - frp

Internet traffic reaches the cluster through [frp](https://github.com/fatedier/frp). A small server passes ports 80 and 443 to `ingress-nginx`, and HTTPS still ends in the cluster.

```
You -> server (frps) <- encrypted tunnel, opened from home <- cluster (frpc) -> ingress-nginx
```

### Set it up

1. Add your SSH key to DigitalOcean, and create an API token there that can read and write. Copy the token, then save it from the clipboard:

   ```bash
   make secret NAME=DIGITALOCEAN_TOKEN
   ```

2. Create the server and its firewall. **This costs money every month.** It shows the plan and asks first. If your key isn't `~/.ssh/id_ed25519.pub`, add `SSH_KEY=<file>`, and run `ssh-add` on its private key so the next step can sign in:

   ```bash
   make edge-apply
   ```

3. Install frp on it. It creates its own token and certificate:

   ```bash
   make tunnel-server
   ```

4. Connect the cluster. This changes no DNS:

   ```bash
   make tunnel-deploy
   ```

5. Test a site through it before you change DNS:

   ```bash
   curl -I --resolve roam.jwnwilson.co.uk:443:$(./scripts/edge-address.sh) https://roam.jwnwilson.co.uk
   ```

6. Point DNS at it: `make dns-apply` here, `make k3s-apply` in `projects/openhands`, `make apply` in `projects/pi_roam`, and `make tf-apply` in `projects/aipet` and `projects/llm_training_service`. They take the address from the connected tunnel, so only run them after `tunnel-deploy` succeeds.

For a server that Terraform didn't make, add `IP=<address>` to `tunnel-server` and `tunnel-deploy`.

### Look after it

| To | Do |
|---|---|
| See whether it is connected | `make tunnel-status` |
| See what would change on the server | `make edge-plan` |
| Replace the server | Every site is offline until the last step. Make sure `kubectl` works [over the home network](#change-the-controller). Run `make edge-forget`, so the old server keeps running, then do steps 2 to 6. Delete the old server in DigitalOcean once every site works |
| Upgrade frp | Change the version and checksum in `infra/frp/server/install.sh`, and the version and digest in `infra/frp/app/kustomization.yaml`. Run `make tunnel-check`, then `tunnel-server` and `tunnel-deploy` |
| Replace the token and certificate | On the server, delete `token`, `server.key` and `server.crt` in `/etc/frp`. Then run `tunnel-server` and `tunnel-deploy`. The certificate lasts 10 years |

- Ubuntu installs its own security updates, but not frp's. Watch [its releases](https://github.com/fatedier/frp/releases).
- Apps see the tunnel's address, not the visitor's. To change that, set `transport.proxyProtocolVersion = "v2"` in `frpc.toml` and `use-proxy-protocol` in ingress-nginx **together**: one without the other breaks every site.


## Traefik (will replace ingress-nginx)

The [plan](docs/traefik-plan.md) has the reasons and the order. Traefik runs beside ingress-nginx, reads the same Ingresses, and can only be reached through the tunnel. Visitors use it only after you switch.

| To | Run |
|---|---|
| Install or update it | `make traefik-deploy` |
| Compare every site through both | `make traefik-check` |
| See whether it is running | `make traefik-status` |

### Change the controller

`kubectl` normally goes through the tunnel, so a failed switch would lock you out. `tunnel-deploy` refuses to switch until `kubectl` uses the home network.

1. At home, send Rancher's name to a node:

   ```bash
   echo "<a node's address> rancher.jwnwilson.co.uk" | sudo tee -a /etc/hosts
   ```

2. Switch. To go back, use `INGRESS=ingress-nginx`:

   ```bash
   make tunnel-deploy IP=$(./scripts/tunnel-address.sh) INGRESS=traefik
   ```

3. Remove the line from `/etc/hosts`. Only do this once every site works.

Later deploys keep your choice.

## Web addresses for apps

One DNS record sends every name under `k3s.jwnwilson.co.uk` to the tunnel, so a new app needs no DNS change. Give its Ingress a name like `myapp.k3s.jwnwilson.co.uk`, and cert-manager gets the certificate:

```yaml
metadata:
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt
spec:
  ingressClassName: nginx
  tls:
    - hosts: [myapp.k3s.jwnwilson.co.uk]
      secretName: myapp-tls
  rules:
    - host: myapp.k3s.jwnwilson.co.uk
```

- **An Ingress puts the app on the internet at once.** Add a login first if it needs one.
- Only use names directly under `k3s`, such as `myapp.k3s`, to keep them simple.
- Apps with a record of their own are unaffected. `rancher.jwnwilson.co.uk` has one, set by the same commands.

`make dns-plan` shows what would change, and `make dns-apply` changes it after asking. Run it again if the tunnel's address changes. `make tf-test` tests these files and the server's, and needs no accounts.

## Rebuild the apps

On a new cluster, once its platform, tunnel and DNS work:

1. See which secrets are missing. Do this **before** you erase anything, because some exist only in the running cluster or on your computer:

   ```bash
   make secrets-check
   ```

2. Install OpenHands and Pi Roam, and give their agents [access](#let-the-agents-use-the-cluster). It refuses a cluster that `make platform-apply` didn't set up:

   ```bash
   make apps-apply
   ```

3. In Rancher, download the new cluster's KubeConfig, and check that its address is `https://rancher.jwnwilson.co.uk`. Save it on GitHub, or the deploys still go to the old cluster:

   ```bash
   base64 -i ~/Downloads/local.yaml | gh secret set KUBE_CONFIG --env production
   ```

4. On GitHub, under **Actions**, run the workflow of `llm_training_service` on `main`. When it has finished, run `aipet`'s.
5. Sign in to Claude in [OpenHands](../openhands/README.md) and [Pi Roam](../pi_roam/README.md).

## App secrets

`scripts/app-secret.sh to-github <secret> <PREFIX>` copies an app's Kubernetes secret to this repo's `production` environment on GitHub, without showing it. The app's deploy puts it back with `to-cluster`, and stops if a value is blank. See [aipet](../aipet/README.md#deployment).

## Temporal: pause / resume

Temporal runs in the `default` namespace as `temporal`, `temporal-ui`, `temporal-worker`
(deployments) and `temporal-db` (statefulset). When it's not in use, scale it to zero to free
CPU/memory. Workflow history is kept in the `data-temporal-db-0` PVC — don't delete it.

```bash
make temporal-down     # scale everything to 0
make temporal-up       # DB first (waits for Ready), then server/UI, then 2 workers
make temporal-status   # show replica counts
```

Override defaults if needed, e.g. `make temporal-up TEMPORAL_WORKER_REPLICAS=1`.

Note: `temporal-db` uses a `local-path` volume, so its pod always reschedules onto the same node.

## Let the agents use the cluster

[OpenHands](../openhands/README.md) and [Pi Roam](../pi_roam/README.md) each have a Kubernetes login that can do nothing by itself. These commands let both read the cluster, and let OpenHands' agent run things in one namespace, `agent-work`:

| Command | What it does |
|---|---|
| `make agent-access-on` | Show what would change, ask, then allow it |
| `make agent-access-off` | Take it all away, at once and without restarting anything. What already runs in `agent-work` keeps running, and so does a command the agent already started in a pod |
| `make agent-access-verify` | Ask the cluster, from inside each agent, what it may do. Both must be running |

The first time, deploy both tools first. A later deploy doesn't switch the access back on.

| They can read | They can't |
|---|---|
| Nodes, namespaces and volumes | Read secrets |
| Workloads, logs, events and settings in `default`, `kube-system`, `cert-manager` and `openhands` | See `pi-roam`, whose logs can hold your sign-in link, or Rancher's namespaces |
| | Change, delete or run anything outside `agent-work` |

### What OpenHands' agent can do in `agent-work`

It can start, change and delete pods, deployments, stateful sets, jobs, services, settings and secrets there, read their logs and run commands in them. The files in [limits](infra/agent-access/limits) set the limits, and the agent can't change those:

- **Network:** the pods reach each other and the internet, but not your home network, your other apps or the Kubernetes API. K3s only blocks a pod a moment after it starts, so every pod must begin with the `guard` in [example.yaml](infra/agent-access/example.yaml), which waits for that.
- **Size:** 20 pods, 8 GB of memory and 6 CPUs in total.
- **Pods:** none that are privileged, use a node's own files, could fake their network address, or run on the control plane or the inference node.
- **Storage:** only temporary. A volume could fill a node's disk, because K3s doesn't enforce its size.
- **Addresses:** no ingresses, open ports on the nodes or paid tunnels. To show you an app, the agent forwards it to one of its sandbox addresses, behind your login.

To remove everything the agent made: `kubectl delete namespace agent-work`, then `make agent-access-on`. Always use that command and not `kubectl apply`, because it puts the limits in place first.

**Permissions add up**, so a wider rule elsewhere on a cluster would undo these limits. The deploys of OpenHands and Pi Roam check for the usual ones, and stop before they change anything. `make agent-access-verify` checks more. List such rules with `kubectl get clusterrolebindings -o wide | grep serviceaccounts`.

**The agents also have internet access, so treat what they can read as something that could leak.** Before you switch it on, check that no app in those namespaces logs passwords, or has them in a ConfigMap or directly in its Deployment instead of in a Secret.

To open another namespace, add it to [namespaces.yaml](infra/agent-access/namespaces.yaml) and run `make agent-access-on`. To close one, remove it there, then run `make agent-access-off` and `make agent-access-on`.

## Auth: refreshing an expired Rancher token

`KUBECONFIG` points at `~/.kube/config.yaml` (set in `~/.zshrc`), which talks to the cluster via
`https://rancher.jwnwilson.co.uk/k8s/clusters/local`. If kubectl reports
`the server has asked for the client to provide credentials`, the Rancher token has expired:

1. Rancher UI → `local` cluster → **Download KubeConfig**
2. The downloaded file uses `https://rancher.local`, which doesn't resolve off-cluster, so only copy the token across:

```bash
NEW=~/Downloads/local.yaml   # path of the downloaded file
kubectl config set-credentials local \
  --token="$(KUBECONFIG=$NEW kubectl config view --raw -o jsonpath='{.users[0].user.token}')"
kubectl get nodes
```
