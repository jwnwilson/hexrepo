---
name: k3s
description: Use when working with the home Kubernetes (K3s, k3, Rancher) cluster - kubectl, manifests, nodes, taints, ingress, certificates, DNS, storage, ECR image pulls, Temporal scaling, projects/raspberry_kube - or when a pod is Pending, ImagePullBackOff, crashing with "exec format error", or kubectl asks for credentials.
---

# Home K3s cluster

K3s on machines at the owner's home, managed with Rancher. The `kubectl` context is `local`.

**Inside OpenHands or Pi Roam on this cluster, `kubectl` can read, but only OpenHands can change anything, and only in the `agent-work` namespace.** It works without setup, and sees nodes and the namespaces in [agent-access](../../../projects/raspberry_kube/infra/agent-access/namespaces.yaml). Secrets, `pi-roam` and Rancher's namespaces are refused on purpose. Don't look for other credentials or a way round a refusal. To change something elsewhere, change the files, open a pull request, and say in it what the owner must run. If everything is refused, the owner has switched the access off.

**To try something in `agent-work`** (OpenHands only), you don't need to ask first. Always pass `-n agent-work`. Start from [example.yaml](../../../projects/raspberry_kube/infra/agent-access/example.yaml), because `kubectl run` and `kubectl create deployment` are refused. Limits you will meet, set in [limits](../../../projects/raspberry_kube/infra/agent-access/limits):

- Every pod needs the example's `guard` as its first init container, unchanged, and every container must drop `NET_RAW`.
- There are no volume claims. Use `emptyDir`, and expect to lose what is in it.
- You can't delete a pod with `--force`. Use `--grace-period=1`.
- Services must be `ClusterIP`, and there are no ingresses. To open an app, run `kubectl port-forward -n agent-work service/<name> 8101:<port>` and use `http://localhost:8101`. To show it to the owner, add `--address 0.0.0.0` and use a free port from 8101 to 8103: `SANDBOX_URLS` has their addresses.
- Pods reach each other and the internet, but no other app on the cluster. All of them together get 8 GB of memory.
- Images need arm64, unless the pod has the toleration and node selector for the x86 node. Private images from ECR don't work.
- Never put real secrets there. Delete what you made when you finish.

**There can be other clusters.** Each is a target: a folder outside this repo, which scripts get as `TARGET`. Without one, they mean home, and so does plain `kubectl`, always. To look around in another, run `TARGET=<folder> projects/raspberry_kube/scripts/on-target.sh kubectl ...`, and never export its login. [Targets](../../../projects/raspberry_kube/README.md#targets-which-cluster) explains them. Keep scripts and manifests free of a cluster's or provider's name: a test checks. The rules below hold for every cluster, and `make up`, `make down`, `make restore` and `scripts/terraform.sh` are for the owner.

## Rules

1. Reading is fine: `get`, `describe`, `logs`, `top`, `diff`. Except Pi Roam's logs, which can hold a link that signs in as the owner: use `make logs` in `projects/pi_roam`, never `kubectl logs`.
2. **Ask the owner before changing anything on the cluster outside `agent-work`, DNS or Auth0**, and say what will change. This includes `apply`, `delete`, `scale`, `rollout restart`, `drain`, `helm` and `terraform apply`.
3. Check the context first: `kubectl config current-context`.
4. Never print secrets: no `kubectl get secret -o yaml`, `kubectl config view --raw` or `.env` contents.
5. Never delete a namespace, StatefulSet or volume claim to fix a problem. The data can't be recovered.
6. Leave `cattle-*`, `fleet-*`, `kube-system`, `cert-manager` and the ingress and tunnel in `default` alone. Every app depends on them.
7. Change files in the repo and deploy from them. The next deploy undoes `kubectl edit` and `kubectl patch`.
8. Test in a temporary namespace, and delete only what you created.

**The repo doesn't describe everything that runs.** Most live apps are in `default`, and some have no manifests here. `aipet-server` is in `projects/aipet/infra/k3s/app`. `llm-api`, Temporal and `ecr-cred-refresh` are in `projects/llm_training_service/infra/k3s/app`. Those in `projects/aipet_be/infra/kubernetes` don't match what is live. Look at the cluster before you change an app, and never apply old manifests over it.

## Nodes

| Node | Type | Use |
|---|---|---|
| `raspberrypimaster` | arm64 | Control plane. Tainted `node-role.kubernetes.io/control-plane` |
| `rasp-worker-01` to `03` | arm64, 8 GB | General use. Pods land here by default |
| `rasp-worker-16gb-05` | arm64, 16 GB | Model training and inference. Tainted `dedicated=inference` |
| `desktop-worker-01` | amd64, 16 GB | The only x86 node, for OpenHands and Pi Roam. Tainted `arch=amd64` |

To use the x86 node, a pod needs both a toleration and a node selector: copy them from [canvas.yaml](../../../projects/openhands/infra/k3s/app/canvas.yaml).

## Add an app

- Manifests go in `projects/<app>/infra`. Copy the layout of [openhands/infra/k3s](../../../projects/openhands/infra/k3s): `app` for manifests, `tf` for DNS.
- Give it its own namespace, resource limits, and network policies that deny by default. Allow `ingress-nginx` to reach the app, and cert-manager's check on port 8089: copy `certificate-checks` from [network.yaml](../../../projects/openhands/infra/k3s/app/network.yaml).
- **Images must support arm64**, unless they run on `desktop-worker-01`. Pin the digest of the multi-platform index: the digest of one platform's image fails on the other with `exec format error`. Check with `docker buildx imagetools inspect <image>`.
- **Private images** are in AWS ECR. In `default`, use the pull secret `ecr-credentials`. The `ecr-cred-refresh` job renews it every 6 hours. It can only pull the repositories in `ecr_pull_repo_arns` in [llm_training_service's Terraform](../../../projects/llm_training_service/infra/tf/aws/environment/main.tf), so add a new one there, or its pods get `403 Forbidden`. Another namespace can't use that secret, so ask the owner how the app should pull, or use a public image.
- **Storage** is `local-path`: a folder on one node's disk, with no copies or backups. The pod can only run on that node, and deleting a claim deletes its data.
- **Internet traffic** comes through an [frp tunnel](../../../projects/raspberry_kube/README.md#ingress---frp) to `ingress-nginx`. Use the ingress class `nginx`. Traefik and ngrok are installed, but no app uses them.
- **Never run `helm upgrade` or `helm rollback` on `ingress-nginx`.** Its image was updated by hand, and Helm would put back an older one. It is to be replaced: see the [plan](../../../projects/raspberry_kube/docs/traefik-plan.md).
- **DNS:** use a name directly under `k3s.jwnwilson.co.uk`, such as `myapp.k3s.jwnwilson.co.uk`. A wildcard record already sends those to the tunnel, so an Ingress puts the app on the internet at once. Any other name needs its own Route 53 record, added with Terraform and pointed at the tunnel:
  `projects/raspberry_kube/scripts/tunnel-address.sh`
- **HTTPS** comes from cert-manager, using the ClusterIssuer `letsencrypt`. Create the DNS record first. Every forced retry can use one of the five certificates a week that Let's Encrypt allows.

Check manifests without changing the cluster. The dry run needs the namespace to exist:

```bash
kubectl diff -f <file>
kubectl apply --dry-run=server -f <file>
```

## When something goes wrong

| Problem | Likely cause |
|---|---|
| `the server has asked for the client to provide credentials` | The Rancher token expired. The owner renews it: see [raspberry_kube](../../../projects/raspberry_kube/README.md) |
| `Pending` | The node is off or full, or the pod lacks a toleration. Read the events in `describe` |
| `exec format error` | The image is for the other CPU type |
| `ImagePullBackOff` from ECR | `kubectl get jobs -n default`: did `ecr-cred-refresh` fail? |
| Permission denied writing files | Compare the user the process runs as with the folder's owner. For a mounted volume, set `fsGroup` on the pod. For a path the image declares as a volume but nothing mounts, Kubernetes makes a root-owned folder: mount a volume there too |
| `getpwuid` or `ENOENT` for the user | The pod's user ID has no `/etc/passwd` entry. Add it to the image or mount one |
| A fixed StatefulSet still runs the broken pod | It doesn't replace a pod that was never ready. With the owner's approval, delete the pod, not the StatefulSet |
| A direct request gets 502 or is refused | Often a network policy doing its job. Test from a pod that is allowed |
| Certificate not ready, order shows `404` | A cert-manager bug. It tries again after an hour. Don't force it |

## Maintenance

The owner does these, or approves each one:

- **Restart a node:** `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data`, restart the machine, wait until `kubectl get node <node>` says `Ready`, then `kubectl uncordon <node>`. Pods with `local-path` storage stay down until it is back.
- **Upgrade K3s:** the control plane first, one minor version at a time. A node must not be newer than the control plane.
- **Pause Temporal:** `make temporal-down`, `temporal-up` and `temporal-status` in `projects/raspberry_kube`.
- **Add a node:** see [raspberry_kube](../../../projects/raspberry_kube/README.md). Join tokens are secrets: the owner types them, never in a chat.
