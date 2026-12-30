TEMPORAL_NS ?= default
TEMPORAL_DB_STS := temporal-db
TEMPORAL_SERVER_DEPLOYS := temporal temporal-ui
TEMPORAL_WORKER_DEPLOY := temporal-worker
TEMPORAL_WORKER_REPLICAS ?= 2
ROLLOUT_TIMEOUT ?= 300s

.PHONY: temporal-up temporal-down temporal-status \
	agent-access-on agent-access-off agent-access-verify \
	dns-test dns-plan dns-apply

DNS_TF := terraform -chdir=infra/tf/aws/dns
# Terraform can't read an `aws login` session itself
DNS_LOGIN = TF_VAR_ingress_ip=$$(kubectl get tunnel -n default ingress-nginx-controller-tunnel \
	-o jsonpath='{.status.hostIP}') || exit 1; \
	[ -n "$$TF_VAR_ingress_ip" ] || { echo "The cluster's tunnel has no address"; exit 1; }; \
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

## Let the agents read the cluster, and OpenHands' agent run things in agent-work. Asks first
agent-access-on:
	@# The comparison needs the namespace. Empty, it allows nothing
	@kubectl get namespace agent-work > /dev/null 2>&1 || \
		kubectl create namespace agent-work --save-config
	@kubectl diff -k infra/agent-access; [ $$? -le 1 ]
	@read -p "Type yes to apply this: " answer; [ "$$answer" = yes ]
	kubectl apply -k infra/agent-access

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
