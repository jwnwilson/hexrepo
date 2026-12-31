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
# The login that nodes-apply saves
NEW_CLUSTER ?= $(HOME)/.kube/new-cluster.yaml
ANSIBLE := 2.21.7
ANSIBLE_PLAYBOOK := uvx --from ansible-core==$(ANSIBLE) ansible-playbook
# The server Terraform made, unless you give another with IP=<address>
SERVER = ip="$(IP)"; [ -n "$$ip" ] || ip=$$(./scripts/edge-address.sh) || exit 1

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

## Install OpenHands and Pi Roam on the new cluster. Asks first
apps-apply:
	@read -p "This installs OpenHands and Pi Roam on the new cluster. Type new-cluster to go on: " name; [ "$$name" = "new-cluster" ]
	@CLUSTER_LOGIN="$(NEW_CLUSTER)" ./scripts/deploy-apps.sh

## Check nodes, apps, certificates, sites and both agents, on the cluster kubectl uses
# "make" and not $(MAKE), which would run all of this even for make -n
cluster-verify:
	@failed=0; ./scripts/check-cluster.sh || failed=1; \
	echo "OpenHands"; make -s -C ../openhands k3s-verify k3s-claude-status || failed=1; \
	echo "Pi Roam"; make -s -C ../pi_roam verify || failed=1; \
	echo "What the agents may do"; ./scripts/agent-access-verify.sh || failed=1; \
	[ $$failed = 0 ] && echo "Everything works." || { echo "Something failed. See the lines above."; exit 1; }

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
nodes-check: infra/nodes/inventory.yaml
	@cd infra/nodes && $(ANSIBLE_PLAYBOOK) -i inventory.yaml playbook.yaml --check --diff

## Turn fresh machines into a K3s cluster. Refuses nodes it didn't set up. Asks first
nodes-apply: infra/nodes/inventory.yaml
	@grep -E '^ +[a-z0-9-]+:$$|ansible_host' infra/nodes/inventory.yaml
	@read -p "This installs K3s on the machines above, and may restart them. Type new-cluster to go on: " name; [ "$$name" = "new-cluster" ]
	@cd infra/nodes && $(ANSIBLE_PLAYBOOK) -i inventory.yaml playbook.yaml

## Build a small cluster in Docker with the same playbook. Touches no real node
nodes-test:
	@ANSIBLE_PLAYBOOK="$$(uv tool run --from ansible-core==$(ANSIBLE) which ansible-playbook)" ./scripts/check-nodes.sh

## Install Traefik, cert-manager, Rancher and monitoring on the new cluster. Asks first
platform-apply:
	@KUBECONFIG="$(NEW_CLUSTER)" kubectl get nodes
	@read -p "This installs or updates the platform on the cluster above. Type new-cluster to go on: " name; [ "$$name" = "new-cluster" ]
	@CLUSTER_LOGIN="$(NEW_CLUSTER)" ./scripts/deploy-platform.sh

## Install the platform on an empty cluster in Docker. Touches no real cluster
platform-test:
	@./scripts/check-platform.sh

infra/nodes/inventory.yaml:
	@echo "Copy infra/nodes/inventory.example.yaml to infra/nodes/inventory.yaml, and fill in your machines."; exit 1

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
	kubectl get pods -n traefik -o wide
	kubectl logs -n traefik deployment/traefik --tail=20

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

## Show what dns-apply would change
dns-plan:
	@$(DNS_LOGIN); $(DNS_TF) init -reconfigure -input=false > /dev/null && $(DNS_TF) plan

## Point *.k3s.jwnwilson.co.uk and rancher.jwnwilson.co.uk to the cluster's tunnel. Shows the changes and asks first
dns-apply:
	@$(DNS_LOGIN); $(DNS_TF) init -reconfigure -input=false > /dev/null && $(DNS_TF) apply
