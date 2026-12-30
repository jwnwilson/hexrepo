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
	dns-test dns-plan dns-apply

DNS_TF := terraform -chdir=infra/tf/aws/dns
# Terraform can't read an `aws login` session itself
DNS_LOGIN = TF_VAR_ingress_ip=$$(./scripts/tunnel-address.sh) || exit 1; \
	creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; \
	export TF_VAR_ingress_ip; eval "$$creds"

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

## Install or update the tunnel on its server: make tunnel-server IP=<address>
tunnel-server:
	@[ -n "$(IP)" ] || { echo "Give the server's address: make $@ IP=<address>"; exit 1; }
	ssh root@$(IP) 'rm -rf /root/frp-install'
	scp -qr infra/frp/server root@$(IP):/root/frp-install
	ssh root@$(IP) /root/frp-install/install.sh

## Install or update the tunnel on the cluster: make tunnel-deploy IP=<address>
## Add INGRESS=traefik or INGRESS=ingress-nginx to change who answers visitors
tunnel-deploy:
	@[ -n "$(IP)" ] || { echo "Give the server's address: make $@ IP=<address>"; exit 1; }
	./scripts/deploy-frp.sh $(IP)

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

## Test the DNS files. Needs no accounts
dns-test:
	$(DNS_TF) init -backend=false -input=false > /dev/null
	$(DNS_TF) test

## Show what dns-apply would change
dns-plan:
	@$(DNS_LOGIN); $(DNS_TF) init -reconfigure -input=false > /dev/null && $(DNS_TF) plan

## Point *.k3s.jwnwilson.co.uk to the cluster's tunnel. Shows the changes and asks first
dns-apply:
	@$(DNS_LOGIN); $(DNS_TF) init -reconfigure -input=false > /dev/null && $(DNS_TF) apply
