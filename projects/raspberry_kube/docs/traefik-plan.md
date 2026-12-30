# Plan: move from ingress-nginx to Traefik

Step 1 is done. The owner approves each step marked **Live**.

## Why

The ingress-nginx project has ended, so it gets no more fixes. Traefik is maintained, and can read the Ingresses we already have, including their `nginx.ingress.kubernetes.io` settings. No app has to be rewritten.

## The idea

Run a second, private Traefik that reads the same Ingresses. Test every site through it while visitors still use ingress-nginx. Then change one setting: where the tunnel's client sends traffic.

```
Now:   server (frps) <- cluster (frpc) -> ingress-nginx -> apps
Test:                    your computer -> Traefik       -> apps
After: server (frps) <- cluster (frpc) -> Traefik       -> apps
```

The switch moves every site at once, because the tunnel passes HTTPS on without reading it. Going back is the same change in reverse. DNS doesn't change.

## Decisions

| Decision | Why |
|---|---|
| Install our own Traefik, in a namespace called `traefik` | The one that comes with K3s is too old to read nginx settings, and K3s controls its version |
| Use the `kubernetesIngressNGINX` provider, and no other | It reads Ingresses of class `nginx`. Without the others, nobody can add a route another way |
| Use 3.8.3 or later, pinned by digest | Earlier versions have security problems, including one in this provider |
| Give it a `ClusterIP` Service, and don't publish its address on the Ingresses | It can't be reached from outside during the test, and the two controllers don't overwrite each other's status |
| Turn off its dashboard and usage reports | Nothing needs them |

## What our sites need

Step 1 compared both controllers on a throwaway cluster with copies of these settings. With the options in `infra/traefik/traefik.yaml`, they behaved the same, apart from what the table says. Check them again with the real apps:

| Setting or part | Used by | What to check |
|---|---|---|
| `limit-rps`, `limit-connections` | `llm-api` | Traefik answers 429 instead of 503. Everyone on the internet shares one limit, because the tunnel hides visitors' addresses. That is already so today. Each of the two Traefik pods counts for itself, so the limit can reach double |
| `proxy-read-timeout`, `proxy-send-timeout` | OpenHands, Pi Roam, Rancher | WebSockets and long chats stay open for more than a minute |
| `proxy-buffer-size` | OpenHands, sandboxes, Pi Roam | Login works. Its cookies are large |
| `proxy-body-size` | OpenHands, sandboxes, Pi Roam, `llm-api` | A file just under the limit uploads, and one over it gets 413. Traefik ignores these limits unless `proxyRequestBuffering` is on |
| HTTP to HTTPS | Every site | Still redirects, but not for certificate checks. Browsers are still told to always use HTTPS, which Traefik doesn't do by itself |
| Certificate checks | cert-manager | Its temporary Ingress names its class in an old annotation, not in `ingressClassName`. Traefik must pick it up, or no certificate renews. It did in the test, with a copy of that Ingress |
| Network policies | OpenHands, Pi Roam, `llm-api`, frp | They only let in pods labelled `ingress-nginx`. Add Traefik beside it |

## Steps

### 1. Prepare (pull request, nothing live)

- Manifests in `infra/traefik`: namespace, permissions, two pods on different nodes, `ClusterIP` Service, resource limits, network policies. Traefik can only read, but that includes every Secret, as ingress-nginx does now.
- `make traefik-deploy`, `traefik-status` and `traefik-check`. The last one asks every site for the same pages through both controllers and shows any difference.
- Let Traefik through the network policies, keeping `ingress-nginx`.
- Let `frpc` reach either controller, and choose which with one setting in `make tunnel-deploy`. Update `check-frp.sh`, `deploy-frp.sh` and both `verify` scripts, which name ingress-nginx.

### 2. Install it beside ingress-nginx (**Live**, visitors see no change)

1. Run `make traefik-deploy`.
2. Deploy the network policies: `make k3s-deploy` in `openhands` and `make deploy` in `pi_roam`. **Both restart, and interrupt running conversations.** `make tunnel-deploy` can wait for step 4.
3. Apply the `llm-api` policy, from `projects/llm_training_service`. This restarts nothing, unlike the project's full deploy, which also trains models on rented GPUs:

   ```bash
   kubectl apply -f infra/k3s/app/llm-api/network-policy.yaml
   ```

4. Run `make traefik-check`. `aipet-kube` and `aipet-llm-api` are leftovers without a DNS record, so differences there don't matter.

### 3. Test through it

Use `kubectl port-forward` and send the sites' names to it:

1. Every site: same status, redirect and certificate as through ingress-nginx.
2. Sign in to OpenHands, Pi Roam, Temporal and Rancher. Hold a chat open for ten minutes.
3. Upload files just under and just over the limits.
4. Go over the limit on `llm-api`, and get 429.
5. Certificates: create a test Ingress, and ask Traefik for its check address. The real test comes in step 4, because Let's Encrypt only reaches the controller behind the tunnel.

**Stop here if anything differs.** Nothing has changed for visitors.

### 4. Switch (**Live**, a few seconds of interruption)

1. Follow [Change the controller](../README.md#change-the-controller). It sends `kubectl` over the home network first, so that you can undo the switch.
2. Keep `/etc/hosts` as it is until the checks below pass.
3. Run `make traefik-check`, and `verify` in `openhands` and `pi_roam`. The owner signs in to both.
4. Issue one certificate for a temporary name under `k3s.jwnwilson.co.uk`.

**To go back:** run the same command with `INGRESS=ingress-nginx`. ingress-nginx is still running.

### 5. Wait two weeks

Leave ingress-nginx running. At least one real certificate must renew.

### 6. Remove ingress-nginx (**Live**, can't be undone quickly)

In this order:

1. Keep the `nginx` IngressClass. Helm would delete it, and Traefik would then ignore every Ingress.
2. Move anything at home that uses the nodes' own addresses, because ingress-nginx answers there.
3. Delete its admission webhook. If it outlives the controller, Kubernetes refuses every Ingress change.
4. Uninstall the Helm release, and check every site.
5. Remove `ingress-nginx` from the network policies, scripts and the `k3s` skill.

K3s's own Traefik and ngrok aren't used either. Remove them separately, not in this move.

## Open questions

- **Should apps see visitors' real addresses?** It would make the limit on `llm-api` count each visitor. frp and Traefik can both do it, but both must change together. Do it after the move, so that a problem has one cause.
- **Does anything at home use the nodes' addresses?** The owner knows best. It decides step 6.2.
