.PHONY: test lint plan apply deploy verify status logs ssh destroy

TF := terraform -chdir=infra/tf
# Passed by environment, so the token never appears in a command line
export HCLOUD_TOKEN := $(shell sed -n 's/^HCLOUD_TOKEN=//p' .env.host 2>/dev/null)
SSH = ssh ops@$$($(TF) output -raw server_ip)

test:
	uv run --frozen pytest --cov=harness --cov-fail-under=80
	$(TF) init -backend=false -input=false > /dev/null
	$(TF) test

lint:
	uv run --frozen ruff check .
	uv run --frozen ruff format --check .
	uv run --frozen mypy src tests
	shellcheck scripts/*.sh infra/host/install.sh infra/host/gh infra/host/git-credential-harness

plan:
	$(TF) init -input=false
	$(TF) plan

# Starts billing. Terraform shows the plan and asks first.
apply:
	$(TF) init -input=false
	$(TF) apply

deploy:
	./scripts/deploy.sh

verify:
	./scripts/verify.sh

status:
	@$(SSH) 'systemctl status --no-pager agent-canvas github-token.timer; sudo docker ps'

logs:
	@$(SSH) 'sudo journalctl -n 200 -u agent-canvas -u github-token'

ssh:
	@$(SSH)

# Deletes the server and its backups
destroy:
	@read -p "Type openhands to delete the server and everything on it: " name; [ "$$name" = "openhands" ]
	$(TF) destroy
