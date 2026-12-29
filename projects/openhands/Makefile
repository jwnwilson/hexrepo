.PHONY: test lint setup secret protect-main up plan apply deploy verify \
	status logs ssh claude-login claude-status copy-key destroy

TF := terraform -chdir=infra/tf
# Passed by environment, so the token never appears in a command line
export HCLOUD_TOKEN := $(shell sed -n 's/^HCLOUD_TOKEN=//p' .env.host 2>/dev/null)
export TF_VAR_ui_host := $(shell sed -n 's/^UI_HOST=//p' .env.host 2>/dev/null)
# Terraform can't read an `aws login` session itself. It only needs it for DNS.
AWS_LOGIN = creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; eval "$$creds"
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

# Prepares this computer and lists what is left to do
setup:
	@./scripts/setup.sh

# Saves the clipboard as a secret: make secret NAME=HCLOUD_TOKEN
secret:
	@./scripts/save-setting.sh $(NAME)

# Stops the agent merging its own work
protect-main:
	@./scripts/protect-main.sh

# Everything from no server to a checked one. Asks before billing starts.
up: setup apply deploy verify

plan:
	$(TF) init -input=false
	@$(AWS_LOGIN); $(TF) plan

# Starts billing. Terraform shows the plan and asks first.
apply:
	$(TF) init -input=false
	@$(AWS_LOGIN); $(TF) apply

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

USE_CLAUDE = sudo systemd-run --quiet --pipe --wait \
	-p EnvironmentFile=/etc/harness/canvas.env -E PYTHONPATH=/opt/harness/src \
	/usr/bin/python3 -m harness.agent_profile

# Signs in to Claude on the server, then makes it the agent OpenHands uses.
# You approve the sign-in in your own browser.
claude-login:
	@ssh -t ops@$$($(TF) output -raw server_ip) '$(CLAUDE) auth login && $(USE_CLAUDE)'

claude-status:
	@$(SSH) '$(CLAUDE) auth status --text'

# Copies the key OpenHands asks for once per browser
copy-key:
	@sed -n 's/^LOCAL_BACKEND_API_KEY=//p' .env.host | tr -d '\n' | pbcopy && echo Copied

# Deletes the server and its backups. Forgets its SSH identity too, because
# Hetzner may give the next server the same address.
destroy:
	@read -p "Type openhands to delete the server and everything on it: " name; [ "$$name" = "openhands" ]
	@ip=$$($(TF) output -raw server_ip); $(AWS_LOGIN); $(TF) destroy && ssh-keygen -R $$ip
