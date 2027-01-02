.PHONY: test lint image check-image publish-image setup secret plan apply deploy \
	verify login-link status logs shell destroy notion-check notion-resume \
	notion-pause plugin-tools sandbox-setup sandbox-key

# Which cluster: home, or the full path of a target's folder. See projects/raspberry_kube
export TARGET ?= home
ON_TARGET := ../raspberry_kube/scripts/on-target.sh
VERSION := 1.12.0
# Older versions of make don't pass TARGET on to $(shell) themselves
IMAGE_NAME = $(shell TARGET='$(TARGET)' $(ON_TARGET) printenv PI_ROAM_IMAGE)
IMAGE = $(or $(IMAGE_NAME),$(error TARGET has no image)):$(VERSION)
SKILL := ../../.agents/skills/code-workflow/scripts
TF := terraform -chdir=infra/tf
HOME_ONLY = [ "$(TARGET)" = home ] || { echo "Only for home"; exit 1; }
# Signs in to AWS, and points the DNS records at the cluster's tunnel
LOGIN = $(HOME_ONLY); creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; eval "$$creds"; \
	TF_VAR_ui_host=$$(./scripts/setting.sh UI_HOST) || exit 1; \
	TF_VAR_ingress_ip=$$(../raspberry_kube/scripts/tunnel-address.sh) || exit 1; \
	export TF_VAR_ui_host TF_VAR_ingress_ip

NOTION_TASKS := $(ON_TARGET) kubectl exec -n pi-roam roam-0 -c roam -- notion-tasks

# Needs Node 26.15.1 or newer. No install scripts, because none are needed.
plugin-tools:
	cd plugin && npm ci --ignore-scripts --no-audit --no-fund

test: plugin-tools
	uv run --frozen pytest
	cd sandbox && uv run --frozen pytest
	cd manager && uv run --frozen pytest
	cd plugin && npm test
	$(TF) init -backend=false -input=false > /dev/null
	$(TF) test

lint: plugin-tools
	uv run --frozen ruff check . image/sandbox/clean
	uv run --frozen ruff format --check . image/sandbox/clean
	uv run --frozen mypy tests
	uv run --frozen mypy image/sandbox/clean
	cd sandbox && uv run --frozen ruff check . bin/open-pr
	cd sandbox && uv run --frozen ruff format --check . bin/open-pr
	cd sandbox && uv run --frozen mypy src tests
	cd sandbox && uv run --frozen mypy bin/open-pr
	cd manager && uv run --frozen ruff check .
	cd manager && uv run --frozen ruff format --check .
	cd manager && uv run --frozen mypy src tests
	shellcheck scripts/*.sh image/approve-pr image/notion-tasks image/sandbox/start image/sandbox/profile.sh
	cd plugin && npm run check

# The cluster's x86 node runs it. Starts from projects/, to reuse OpenHands' git setup.
image:
	docker build --platform linux/amd64 --build-context skill=$(SKILL) \
		-f image/Dockerfile -t $(IMAGE) ..

# Starts the image as locked down as on the cluster
check-image:
	./scripts/check-image.sh $(IMAGE)

# GitHub Actions runs this on main, then deploys the digest it prints
publish-image:
	@docker push -q $(IMAGE) > /dev/null
	@docker inspect --format '{{index .RepoDigests 0}}' $(IMAGE) | cut -d @ -f 2

# Creates .env.roam and lists what is left to do
setup:
	@./scripts/setup.sh

# Saves the clipboard as a secret: make secret NAME=ANTHROPIC_API_KEY
secret:
	@$(ON_TARGET) sh -c 'ENV_FILE="$$ROAM_SETTINGS/.env.roam" ../openhands/scripts/save-setting.sh "$$1"' sh $(NAME)

plan:
	@$(LOGIN); $(TF) init -input=false && $(TF) plan

apply:
	@$(LOGIN); $(TF) init -input=false && $(TF) apply

deploy:
	./scripts/deploy.sh

# Saves the settings of the previews' login, and lists the Auth0 addresses to allow.
# Run it, and `make apply`, before the first deploy with sandboxes
sandbox-setup:
	@./scripts/sandbox-setup.sh

# Lets Pi Roam sign in to its sandboxes. Add them there as SSH machines first
sandbox-key:
	@./scripts/sandbox-key.sh

verify:
	./scripts/verify.sh

# Prints a one-time link that signs a browser in as the owner
login-link:
	@./scripts/login-link.sh

status:
	@$(ON_TARGET) kubectl get -n pi-roam pods,pvc,ingress,certificate -o wide

logs:
	@./scripts/logs.sh

shell:
	@$(ON_TARGET) kubectl exec -n pi-roam roam-0 -c roam -it -- bash

# Tests the Notion and GitHub connections, and lists the waiting tasks
notion-check:
	@$(NOTION_TASKS) check

# Lets Pi Roam start To Do tasks and answer replies
notion-resume: notion-check
	@$(NOTION_TASKS) resume
	@echo "On. Tasks start once nobody has edited them for about three minutes."

# Starts no more tasks or replies, and merges nothing. A running turn finishes.
notion-pause:
	@$(NOTION_TASKS) pause
	@echo "Paused."

# Deletes the DNS records, then Pi Roam and its files on the node
destroy:
	@$(HOME_ONLY)
	@echo "This deletes every session, sign-in and any work not pushed to GitHub."
	@read -p "Type pi-roam to delete them: " name; [ "$$name" = "pi-roam" ]
	@$(LOGIN); $(TF) init -input=false && $(TF) destroy
	$(ON_TARGET) kubectl delete namespace pi-roam
