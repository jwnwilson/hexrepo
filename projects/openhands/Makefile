.PHONY: test lint setup secret protect-main check-settings up plan apply deploy verify \
	status logs ssh claude-login claude-status copy-key destroy

TF := terraform -chdir=infra/tf
# Passed by environment, so the token never appears in a command line.
# Terraform can't read an `aws login` session itself. It only needs it for DNS.
LOGIN = HCLOUD_TOKEN=$$(./scripts/setting.sh HCLOUD_TOKEN) || exit 1; \
	TF_VAR_ui_host=$$(./scripts/setting.sh UI_HOST) || exit 1; \
	export HCLOUD_TOKEN TF_VAR_ui_host; \
	creds=$$(aws configure export-credentials --format env) \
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

check-settings:
	@PYTHONPATH=src uv run --frozen python -m harness.settings .

# Everything from no server to a checked one. Asks before billing starts.
up: setup check-settings apply deploy verify

plan:
	$(TF) init -input=false
	@$(LOGIN); $(TF) plan

# Starts billing. Terraform shows the plan and asks first.
apply:
	$(TF) init -input=false
	@$(LOGIN); $(TF) apply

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
	@key=$$(./scripts/setting.sh LOCAL_BACKEND_API_KEY) && printf %s "$$key" | pbcopy && echo Copied

# Deletes the server and its backups. Forgets its SSH identity too, because
# Hetzner may give the next server the same address.
destroy:
	@read -p "Type openhands to delete the server and everything on it: " name; [ "$$name" = "openhands" ]
	$(TF) init -input=false
	@ip=$$($(TF) output -raw server_ip); $(LOGIN); $(TF) destroy && ssh-keygen -R $$ip
