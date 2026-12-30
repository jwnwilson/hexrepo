.PHONY: test lint image check-image publish-image setup secret plan apply deploy \
	verify login-link status logs shell destroy

IMAGE := ghcr.io/jwnwilson/pi-roam:1.12.0
TF := terraform -chdir=infra/tf
# Signs in to AWS, and points the DNS record at the cluster's tunnel
LOGIN = creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; eval "$$creds"; \
	TF_VAR_ui_host=$$(./scripts/setting.sh UI_HOST) || exit 1; \
	TF_VAR_ingress_ip=$$(kubectl get tunnel -n default ingress-nginx-controller-tunnel \
	-o jsonpath='{.status.hostIP}') || exit 1; \
	[ -n "$$TF_VAR_ingress_ip" ] || { echo "The cluster's tunnel has no address"; exit 1; }; \
	export TF_VAR_ui_host TF_VAR_ingress_ip

test:
	uv run --frozen pytest
	$(TF) init -backend=false -input=false > /dev/null
	$(TF) test

lint:
	uv run --frozen ruff check .
	uv run --frozen ruff format --check .
	uv run --frozen mypy tests
	shellcheck scripts/*.sh

# The cluster's x86 node runs it. Starts from projects/, to reuse OpenHands' git setup.
image:
	docker build --platform linux/amd64 -f image/Dockerfile -t $(IMAGE) ..

# Starts the image as locked down as on the cluster
check-image:
	./scripts/check-image.sh $(IMAGE)

# GitHub Actions runs this on main
publish-image:
	docker push $(IMAGE)
	@echo "Put this digest in infra/app/kustomization.yaml:"
	@docker inspect --format '{{index .RepoDigests 0}}' $(IMAGE)

# Creates .env.roam and lists what is left to do
setup:
	@./scripts/setup.sh

# Saves the clipboard as a secret: make secret NAME=ANTHROPIC_API_KEY
secret:
	@ENV_FILE=../pi_roam/.env.roam ../openhands/scripts/save-setting.sh $(NAME)

plan:
	$(TF) init -input=false
	@$(LOGIN); $(TF) plan

apply:
	$(TF) init -input=false
	@$(LOGIN); $(TF) apply

deploy:
	./scripts/deploy.sh

verify:
	./scripts/verify.sh

# Prints a one-time link that signs a browser in as the owner
login-link:
	@./scripts/login-link.sh

status:
	@kubectl get -n pi-roam pods,pvc,ingress,certificate -o wide

logs:
	@./scripts/logs.sh

shell:
	@kubectl exec -n pi-roam roam-0 -c roam -it -- bash

# Deletes the DNS record, then Pi Roam and its files on the node
destroy:
	@echo "This deletes every session, sign-in and any work not pushed to GitHub."
	@read -p "Type pi-roam to delete them: " name; [ "$$name" = "pi-roam" ]
	$(TF) init -input=false
	@$(LOGIN); $(TF) destroy
	kubectl delete namespace pi-roam
