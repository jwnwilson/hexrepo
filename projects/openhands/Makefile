.PHONY: test lint plan apply deploy verify status logs ssh claude-login claude-status destroy

TF := terraform -chdir=infra/tf
# Passed by environment, so the token never appears in a command line
export HCLOUD_TOKEN := $(shell sed -n 's/^HCLOUD_TOKEN=//p' .env.host 2>/dev/null)
export TF_VAR_ui_host := $(shell sed -n 's/^UI_HOST=//p' .env.host 2>/dev/null)
# Terraform can't read an `aws login` session itself. It only needs it for DNS.
AWS_LOGIN = eval "$$(aws configure export-credentials --format env)"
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
	@$(AWS_LOGIN) && $(TF) plan

# Starts billing. Terraform shows the plan and asks first.
apply:
	$(TF) init -input=false
	@$(AWS_LOGIN) && $(TF) apply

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

CLAUDE = sudo -iu agent /home/agent/claude/node_modules/.bin/claude

# Signs in to Claude on the server. You approve it in your own browser.
claude-login:
	@ssh -t ops@$$($(TF) output -raw server_ip) '$(CLAUDE) auth login'

claude-status:
	@$(SSH) '$(CLAUDE) auth status --text'

# Deletes the server and its backups
destroy:
	@read -p "Type openhands to delete the server and everything on it: " name; [ "$$name" = "openhands" ]
	@$(AWS_LOGIN) && $(TF) destroy
