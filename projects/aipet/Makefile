TF_DIR     ?= infra/tf/aws/environment
AWS_REGION ?= us-east-1
ENV_FILE   ?= apps/server/.env
# Not := because only the Terraform commands need the cluster. An empty address fails
TF_VARS     = -var vps_ip=$$(../raspberry_kube/scripts/tunnel-address.sh)

.PHONY: help install dev build test aws-env tf-init tf-plan tf-apply

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  %-20s %s\n", $$1, $$2}'

install: ## Install dependencies
	pnpm install --frozen-lockfile

dev: ## Start client + server in dev mode
	pnpm dev

build: ## Build all apps
	pnpm build

test: ## Run all tests
	pnpm --filter server test
	pnpm --filter client test

aws-env: ## Write current AWS session credentials into apps/server/.env
	@grep -v '^AWS_' $(ENV_FILE) > $(ENV_FILE).tmp && mv $(ENV_FILE).tmp $(ENV_FILE) || true
	@aws configure export-credentials --format env-no-export \
		| grep -v '^AWS_CREDENTIAL_EXPIRATION' >> $(ENV_FILE)
	@echo "AWS_DEFAULT_REGION=$(AWS_REGION)" >> $(ENV_FILE)
	@echo "AWS credentials written to $(ENV_FILE)"

tf-init: ## Set up Terraform
	terraform -chdir=$(TF_DIR) init

tf-plan: ## Preview infrastructure changes
	terraform -chdir=$(TF_DIR) plan $(TF_VARS)

tf-apply: ## Apply infrastructure changes (owner only)
	terraform -chdir=$(TF_DIR) apply $(TF_VARS)
