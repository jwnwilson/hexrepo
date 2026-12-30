# Raspberry PI Kubernetes

## Cluster Setup

### Raspberry PI Prep

1. Insert micro SSD card and run raspberry pi imager
2. Select default 64 bit OS and select customise OS
    - Machine name, Set wifi and password auth
3. Insert micro SSD card into raspberry pi 
4. Boot up raspberry bi and attemp to ssh into it using it's local network IP
5. Append "cgroup_memory=1 cgroup_enable=memory" to /boot/firmware/cmdline.txt
6. Run "sudo apt update && sudo apt install iptables"
7. Restart raspberry pi
8. Repeat 1-7. for each node

### K3 installation 

1. Install K3 master node:
    - https://docs.k3s.io/quick-start
    - `curl -sfL https://get.k3s.io | K3S_NODE_NAME=rasp-kube-master sh -`
2. Get master node token with:
    - `sudo cat /var/lib/rancher/k3s/server/node-token`
2. Install worker K3 nodes (for each worker change node name number):
    `curl -sfL https://get.k3s.io | K3S_URL=https://<master-ip>:6443 K3S_TOKEN=<master-node-token> K3S_NODE_NAME=rasp-worker-01 sh -`

Confirm nodes are live on master with:

`kubectrl get nodes`

## Auth

1. Setup ~/.kube/config on master node
2. Copy master node ~/.kube/config -> local machine ~/.kube/config
3. Update host to master node ip
4. Confirm kubectl setup with `kubectrl get nodes`

## Ingress - Inlets

Note: Tried ngrok and removing as cost is too high.

1 Setup digital ocean and follow these docs:
https://docs.inlets.dev/tutorial/kubernetes-ingress/#install-the-inlets-operator

## Ingress - frp (replaces inlets)

**Not live yet.** [frp](https://github.com/fatedier/frp) does the same job as inlets without the subscription. A small server passes ports 80 and 443 to `ingress-nginx`, and HTTPS still ends in the cluster. It runs next to inlets until DNS moves.

```
You -> server (frps) <- encrypted tunnel, opened from home <- cluster (frpc) -> ingress-nginx
```

### Set it up

1. Create a DigitalOcean droplet: Ubuntu 24.04, the smallest x86 size, your SSH key, no password. Don't reuse the inlets one, because the inlets operator owns it.
2. Install the server. It creates its own token and certificate:

   ```bash
   make tunnel-server IP=<address>
   ```

3. Connect the cluster. This changes no DNS:

   ```bash
   make tunnel-deploy IP=<address>
   ```

4. Test a site through it while everyone else still uses inlets:

   ```bash
   curl -I --resolve roam.jwnwilson.co.uk:443:<address> https://roam.jwnwilson.co.uk
   ```

### Move from inlets

1. Change the Makefiles in `openhands` and `pi_roam`. They read the address from the inlets `Tunnel`, so until then their `apply` commands point DNS back at inlets. The new address is in:

   ```bash
   kubectl get configmap -n frp frp-server -o jsonpath='{.data.address}'
   ```

2. Move one record, then test logging in, a long agent conversation and `kubectl`. Then move the rest, including records Terraform doesn't manage.
3. Leave both running for a few days, and check that a certificate renews.
4. Delete the inlets `Tunnel`, check that its droplet is gone, then cancel the subscription.

To go back before step 4, point the records at the inlets address again.

### Look after it

| To | Do |
|---|---|
| See whether it is connected | `make tunnel-status` |
| Upgrade frp | Change the version and checksum in `infra/frp/server/install.sh`, and the version and digest in `infra/frp/app/kustomization.yaml`. Run `make tunnel-check`, then `tunnel-server` and `tunnel-deploy` |
| Replace the token and certificate | On the server, delete `token`, `server.key` and `server.crt` in `/etc/frp`. Then run `tunnel-server` and `tunnel-deploy`. The certificate lasts 10 years |

- Ubuntu installs its own security updates, but not frp's. Watch [its releases](https://github.com/fatedier/frp/releases).
- Apps see the tunnel's address, not the visitor's. To change that, set `transport.proxyProtocolVersion = "v2"` in `frpc.toml` and `use-proxy-protocol` in ingress-nginx **together**, after inlets is gone: one without the other breaks every site.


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

## Cert Manager setup

# To do

1. Document inlet setup 

## ECR auth setup
export USERNAME=noelwilson
export IP=192.168.1.49
scp ./ecr-credential-provider $USERNAME@$IP:/tmp
ssh $USERNAME@$IP "chmod +x /tmp/ecr-credential-provider"
ssh $USERNAME@$IP "mv /tmp/ecr-credential-provider /var/lib/rancher/credentialprovider/bin/ecr-credential-provider" 
kubectl apply -f ./infra/credential-provider-config.yaml
