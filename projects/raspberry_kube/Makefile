TEMPORAL_NS ?= default
TEMPORAL_DB_STS := temporal-db
TEMPORAL_SERVER_DEPLOYS := temporal temporal-ui
TEMPORAL_WORKER_DEPLOY := temporal-worker
TEMPORAL_WORKER_REPLICAS ?= 2
ROLLOUT_TIMEOUT ?= 300s

.PHONY: temporal-up temporal-down temporal-status \
	tunnel-check tunnel-server tunnel-deploy tunnel-status \
	traefik-deploy traefik-check traefik-status \
	agent-access-on agent-access-off agent-access-verify \
	nodes-check nodes-apply nodes-test platform-apply platform-test \
	secret edge-plan edge-apply edge-forget dns-plan dns-apply tf-test

# Which cluster: home, or the full path of a target's folder. See README.md
export TARGET ?= home
DNS_TF := terraform -chdir=infra/tf/aws/dns
# Terraform can't read an `aws login` session itself
DNS_LOGIN = TF_VAR_ingress_ip=$$(./scripts/tunnel-address.sh) || exit 1; \
	creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; \
	export TF_VAR_ingress_ip; eval "$$creds"
EDGE_TF := terraform -chdir=infra/tf/edge
SSH_KEY ?= $(HOME)/.ssh/id_ed25519.pub
# Passed by environment, so the token never appears in a command line
EDGE_LOGIN = DIGITALOCEAN_TOKEN=$$(ENV_FILE=../raspberry_kube/.env.edge ../openhands/scripts/setting.sh DIGITALOCEAN_TOKEN) || exit 1; \
	key=$$(ssh-keygen -E md5 -lf "$(SSH_KEY)") || exit 1; \
	TF_VAR_ssh_key_fingerprint=$$(echo "$$key" | cut -d ' ' -f 2 | cut -d : -f 2-); \
	creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; \
	export DIGITALOCEAN_TOKEN TF_VAR_ssh_key_fingerprint; eval "$$creds"
export ANSIBLE := 2.21.7
# These two change a whole cluster, so they never guess which
NAMED = [ "$(origin TARGET)" != file ] || { echo "Say which cluster, such as TARGET=~/clusters/acme"; exit 1; }
# The server Terraform made, unless you give another with IP=<address>
SERVER = ip="$(IP)"; [ -n "$$ip" ] || ip=$$(./scripts/edge-address.sh) || exit 1

# What only home has. These use the usual login, which is home's
.PHONY: home-only
temporal-up temporal-down temporal-status secrets-check edge-plan edge-apply edge-forget tunnel-server \
tunnel-deploy tunnel-status traefik-check agent-access-on agent-access-off agent-access-verify dns-plan dns-apply: home-only
home-only:
	@[ "$(TARGET)" = home ] || { echo "Only for home"; exit 1; }

.PHONY: check up verify down
## Check a target's tools, settings and cluster. Changes nothing
check:
	@./scripts/check.sh

## Set up a target's whole cluster, or bring it up to date. Asks first
up:
	@$(NAMED); ./scripts/up.sh

## Check a target's nodes, apps, certificates, sites and agents
verify:
	@./scripts/verify.sh

## Delete a target. Asks first, and refuses a protected one
down:
	@$(NAMED); ./scripts/down.sh

.PHONY: backup restore
## Copy Pi Roam's sessions and settings to ~/cluster-backups. Stops it meanwhile. Asks first
backup:
	@./scripts/backup.sh save

## Put a copy back, over what is there: make restore FILE=... TARGET=... Asks first
restore:
	@$(NAMED); ./scripts/backup.sh restore "$(FILE)"

## Scale Temporal back up: DB first, then server/UI, then workers
temporal-up:
	kubectl scale sts $(TEMPORAL_DB_STS) --replicas=1 -n $(TEMPORAL_NS)
	kubectl rollout status sts/$(TEMPORAL_DB_STS) -n $(TEMPORAL_NS) --timeout=$(ROLLOUT_TIMEOUT)
	kubectl scale deploy $(TEMPORAL_SERVER_DEPLOYS) --replicas=1 -n $(TEMPORAL_NS)
	kubectl rollout status deploy/temporal -n $(TEMPORAL_NS) --timeout=$(ROLLOUT_TIMEOUT)
	kubectl scale deploy $(TEMPORAL_WORKER_DEPLOY) --replicas=$(TEMPORAL_WORKER_REPLICAS) -n $(TEMPORAL_NS)
	kubectl rollout status deploy/$(TEMPORAL_WORKER_DEPLOY) -n $(TEMPORAL_NS) --timeout=$(ROLLOUT_TIMEOUT)

## Scale Temporal to zero (data in the temporal-db PVC is kept)
temporal-down:
	kubectl scale deploy $(TEMPORAL_SERVER_DEPLOYS) $(TEMPORAL_WORKER_DEPLOY) --replicas=0 -n $(TEMPORAL_NS)
	kubectl scale sts $(TEMPORAL_DB_STS) --replicas=0 -n $(TEMPORAL_NS)

## Show Temporal workload replica counts
temporal-status:
	kubectl get deploy/temporal deploy/temporal-ui deploy/$(TEMPORAL_WORKER_DEPLOY) sts/$(TEMPORAL_DB_STS) -n $(TEMPORAL_NS)

## Test both ends of the frp tunnel in Docker, without touching the server or cluster
tunnel-check:
	./scripts/check-frp.sh

.PHONY: secrets-check apps-apply cluster-verify
## List the secrets that a rebuild needs and can't find. Never shows a value
secrets-check:
	@./scripts/check-secrets.sh

## Install the agents on a new cluster. Asks first
apps-apply:
	@bash -c 'source scripts/target.sh && confirm "This installs $$APPS on the new cluster." && ./scripts/deploy-apps.sh'

## The same as verify
cluster-verify: verify

## Save the clipboard as a secret: make secret NAME=DIGITALOCEAN_TOKEN
secret:
	@[ -e .env.edge ] || (umask 077 && cp .env.edge.example .env.edge)
	@ENV_FILE=../raspberry_kube/.env.edge ../openhands/scripts/save-setting.sh $(NAME)

## Show what edge-apply would change
edge-plan:
	@$(EDGE_LOGIN); $(EDGE_TF) init -input=false > /dev/null && $(EDGE_TF) plan

## Create or change the tunnel's server and firewall. A new server costs money. Asks first
edge-apply:
	@$(EDGE_LOGIN); $(EDGE_TF) init -input=false > /dev/null && $(EDGE_TF) apply

## Stop managing the server but leave it running, so edge-apply creates a new one
edge-forget:
	@read -p "The next edge-apply will create a second server, which costs money. Type frp-tunnel to go on: " name; [ "$$name" = "frp-tunnel" ]
	@$(EDGE_LOGIN); $(EDGE_TF) init -input=false > /dev/null && $(EDGE_TF) state rm digitalocean_droplet.tunnel

## Show what nodes-apply would change on each node. Changes nothing
nodes-check:
	@./scripts/nodes.sh check

## Turn fresh machines into a K3s cluster. Refuses nodes it didn't set up. Asks first
nodes-apply:
	@./scripts/nodes.sh apply

## Build a small cluster in Docker with the same playbook. Touches no real node
nodes-test:
	@ANSIBLE_PLAYBOOK="$$(uv tool run --from ansible-core==$(ANSIBLE) which ansible-playbook)" ./scripts/check-nodes.sh home & home=$$!; \
	ANSIBLE_PLAYBOOK="$$(uv tool run --from ansible-core==$(ANSIBLE) which ansible-playbook)" ./scripts/check-nodes.sh rented; rented=$$?; \
	wait $$home && [ $$rented = 0 ]

## Install Traefik, cert-manager, Rancher and monitoring on a new cluster. Asks first
platform-apply:
	@bash -c 'source scripts/target.sh && KUBECONFIG=$$NEW_LOGIN kubectl get nodes && \
		confirm "This installs or updates the platform on the cluster above." && ./scripts/deploy-platform.sh'

## Install the platform on an empty cluster in Docker. Touches no real cluster
platform-test:
	@./scripts/check-platform.sh tunnel
	@./scripts/check-platform.sh direct

## Install or update the tunnel on its server. Add IP=<address> for one Terraform didn't make
tunnel-server:
	@$(SERVER); ssh root@$$ip 'rm -rf /root/frp-install' \
	&& scp -qr infra/frp/server root@$$ip:/root/frp-install \
	&& ssh root@$$ip /root/frp-install/install.sh

## Install or update the tunnel on the cluster. Add IP=<address> for a server Terraform didn't make
## Add INGRESS=traefik or INGRESS=ingress-nginx to change who answers visitors
tunnel-deploy:
	@$(SERVER); ./scripts/deploy-frp.sh $$ip

## Show the tunnel's client and its last messages
tunnel-status:
	kubectl get pods -n frp -o wide
	kubectl logs -n frp deployment/frpc --tail=20

## Install or update Traefik beside ingress-nginx. Visitors don't notice
traefik-deploy:
	./scripts/deploy-traefik.sh

## Compare every site through ingress-nginx and Traefik. Changes nothing
traefik-check:
	@./scripts/check-traefik.sh

## Show Traefik and its last messages
traefik-status:
	@./scripts/on-target.sh kubectl get pods -n traefik -o wide
	@./scripts/on-target.sh kubectl logs -n traefik deployment/traefik --tail=20

## Let the agents read the cluster, and OpenHands' agent run things in agent-work. Asks first
agent-access-on:
	@./scripts/agent-access-on.sh

## Take all of that away, at once. What runs in agent-work keeps running
agent-access-off:
	kubectl delete clusterrolebindings,clusterroles -l agent-access=true
	kubectl delete rolebindings -A -l agent-access=true

## Check what each agent may and may not do
agent-access-verify:
	@./scripts/agent-access-verify.sh

## Test the Terraform files. Needs no accounts
tf-test:
	$(DNS_TF) init -backend=false -input=false > /dev/null
	$(DNS_TF) test
	$(EDGE_TF) init -backend=false -input=false > /dev/null
	$(EDGE_TF) test
	@for folder in infra/tf/server/* infra/tf/dns/* infra/tf/auth/*; do echo "$$folder"; \
		terraform -chdir=$$folder init -backend=false -input=false > /dev/null && terraform -chdir=$$folder test || exit 1; done

## Show what dns-apply would change
dns-plan:
	@$(DNS_LOGIN); $(DNS_TF) init -reconfigure -input=false > /dev/null && $(DNS_TF) plan

## Point *.k3s.jwnwilson.co.uk and rancher.jwnwilson.co.uk to the cluster's tunnel. Shows the changes and asks first
dns-apply:
	@$(DNS_LOGIN); $(DNS_TF) init -reconfigure -input=false > /dev/null && $(DNS_TF) apply
