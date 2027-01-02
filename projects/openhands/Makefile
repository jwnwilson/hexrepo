.PHONY: test lint check-canvas setup secret protect-main check-settings up plan apply deploy verify \
	status logs ssh claude-login claude-status destroy \
	notion-check notion-resume notion-pause \
	k3s-setup k3s-approver k3s-plan k3s-apply k3s-deploy k3s-verify k3s-status k3s-logs \
	k3s-notion-check k3s-notion-resume k3s-notion-pause \
	k3s-shell k3s-claude-login k3s-claude-status k3s-destroy

TF := terraform -chdir=infra/tf
# Passed by environment, so the token never appears in a command line.
# Terraform can't read an `aws login` session itself. It only needs it for DNS.
LOGIN = HCLOUD_TOKEN=$$(./scripts/setting.sh HCLOUD_TOKEN) || exit 1; \
	TF_VAR_ui_host=$$(./scripts/setting.sh UI_HOST) || exit 1; \
	export HCLOUD_TOKEN TF_VAR_ui_host; \
	$(AWS_LOGIN)
AWS_LOGIN = creds=$$(aws configure export-credentials --format env) \
	|| { echo "Sign in to AWS first: aws login"; exit 1; }; eval "$$creds"
K3S_TF := terraform -chdir=infra/k3s/tf
SSH = ssh ops@$$($(TF) output -raw server_ip)

test:
	npm --prefix apps/chat-extras ci --no-fund --no-audit
	npm --prefix apps/chat-extras test
	npm --prefix apps/task-board ci --no-fund --no-audit
	npm --prefix apps/task-board test
	uv run --frozen pytest --cov=harness --cov=harness_helper --cov-fail-under=80
	$(TF) init -backend=false -input=false > /dev/null
	$(TF) test
	$(K3S_TF) init -backend=false -input=false > /dev/null
	$(K3S_TF) test

lint:
	uv run --frozen ruff check .
	uv run --frozen ruff format --check .
	uv run --frozen mypy src tests
	shellcheck scripts/*.sh infra/host/install.sh infra/host/gh infra/host/git-credential-harness \
		infra/k3s/app/*.sh ../raspberry_kube/scripts/*.sh

# Whether a release of OpenHands still has what our App relies on
check-canvas:
	@./scripts/check-canvas.sh $(VERSION)

# Prepares this computer and lists what is left to do
setup:
	@./scripts/setup.sh

# Saves the clipboard as a secret: make secret NAME=HCLOUD_TOKEN
secret:
	@./scripts/save-setting.sh $(NAME)

# Stops anything reaching main without your approval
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
	@$(SSH) 'systemctl status --no-pager agent-canvas github-token.timer harness-helper.timer task-board.socket; sudo docker ps'

logs:
	@$(SSH) 'sudo journalctl -n 200 -u agent-canvas -u github-token -u harness-helper -u task-board'

ssh:
	@$(SSH)

CLAUDE = sudo -iu agent /home/agent/claude/node_modules/.bin/claude

ON_HOST = sudo systemd-run --quiet --pipe --wait \
	-p EnvironmentFile=/etc/harness/canvas.env -E PYTHONPATH=/opt/harness/src \
	/usr/bin/python3 -m $(1)

# Signs in to Claude on the server, then makes it the agent OpenHands uses.
# You approve the sign-in in your own browser.
claude-login:
	@ssh -t ops@$$($(TF) output -raw server_ip) '$(CLAUDE) auth login && \
	$(call ON_HOST,harness.agent_profile) && $(call ON_HOST,harness.weekly_review)'

claude-status:
	@$(SSH) '$(CLAUDE) auth status --text'

# The service's own user and folder, which holds the view chosen on the task board
NOTION_CHECK = sudo systemd-run --quiet --pipe --wait -p DynamicUser=yes \
	-p User=notion-station -p StateDirectory=notion-station -p StateDirectoryMode=0700 \
	-p SupplementaryGroups=agent -p EnvironmentFile=/etc/harness/notion.env \
	-p EnvironmentFile=/etc/harness/canvas.env -E PYTHONPATH=/opt/harness/src \
	/usr/bin/python3 -m harness_helper.interactor.openhands --check
NOTION_SWITCH = /var/lib/notion-station/on

# Tests the connections and lists the To Do tasks. Changes nothing.
notion-check:
	@$(SSH) '$(NOTION_CHECK)'

# Lets the server start To Do tasks and answer replies. Runs the service once first, because that
# creates the folder the switch is in.
notion-resume: notion-check
	@if [ -f .env.k3s ]; then \
		case "$$(kubectl $(IN_HELPER) -- sh -c 'test -e $(NOTION_SWITCH) && echo on || echo off')" in \
			off) ;; \
			on) echo "The cluster is taking tasks. Run make k3s-notion-pause first."; exit 1 ;; \
			*) echo "Couldn't check whether the cluster is taking tasks, so nothing changed."; exit 1 ;; \
		esac; fi
	@$(SSH) 'sudo systemctl start harness-helper && sudo touch $(NOTION_SWITCH)'
	@echo "On. Tasks start once nobody has edited them for about three minutes."

# Starts no more tasks or replies, and merges nothing. A running turn finishes.
notion-pause:
	@$(SSH) 'sudo rm -f $(NOTION_SWITCH)'
	@echo "Paused."

# Deletes the server and its backups. Forgets its SSH identity too, because
# Hetzner may give the next server the same address.
destroy:
	@read -p "Type openhands to delete the server and everything on it: " name; [ "$$name" = "openhands" ]
	$(TF) init -input=false
	@ip=$$($(TF) output -raw server_ip); $(LOGIN); $(TF) destroy && ssh-keygen -R $$ip

# --- The same thing on the home K3s cluster. See README.md. ---

IN_CANVAS = exec -n openhands canvas-0 -c canvas
IN_HELPER = exec -n openhands deployment/harness-helper -c harness-helper
# The copy of Claude Code that comes with OpenHands' image
K3S_CLAUDE = /acp-node/lib/node_modules/@agentclientprotocol/claude-agent-acp/node_modules/@anthropic-ai/claude-agent-sdk-linux-x64/claude
# The DNS record follows the cluster's tunnel, so its address is never typed
K3S_LOGIN = TF_VAR_ui_host=$$(ENV_FILE=.env.k3s ./scripts/setting.sh UI_HOST) || exit 1; \
	TF_VAR_ingress_ip=$$(../raspberry_kube/scripts/tunnel-address.sh) || exit 1; \
	export TF_VAR_ui_host TF_VAR_ingress_ip; $(AWS_LOGIN)

# Lets you approve with a comment in Notion: make k3s-approver APP_ID=123 KEY=~/Downloads/x.pem
# If several people can write in your Notion, add OWNER="Your Name"
k3s-approver:
	@PYTHONPATH=src uv run --frozen python -m harness_helper.interactor.approver_setup . "$(KEY)" --app-id "$(APP_ID)" --owner "$(OWNER)"

k3s-setup:
	@./scripts/k3s-setup.sh

k3s-plan:
	@$(K3S_LOGIN); $(K3S_TF) init -input=false && $(K3S_TF) plan

k3s-apply:
	@$(K3S_LOGIN); $(K3S_TF) init -input=false && $(K3S_TF) apply

k3s-deploy:
	./scripts/k3s-deploy.sh

k3s-verify:
	./scripts/k3s-verify.sh

k3s-status:
	@kubectl get -n openhands pods,pvc,ingress,certificate -o wide

k3s-logs:
	@kubectl logs -n openhands canvas-0 --all-containers --prefix --tail=100
	@kubectl logs -n openhands deployment/harness-helper --all-containers --prefix --tail=100
	@kubectl logs -n openhands deployment/login --prefix --tail=50

k3s-shell:
	@kubectl $(IN_CANVAS) -it -- bash

k3s-claude-login:
	@kubectl $(IN_CANVAS) -it -- $(K3S_CLAUDE) auth login
	@kubectl $(IN_CANVAS) -- env PYTHONPATH=/opt/harness/src \
		sh -c 'python3 -m harness.agent_profile && python3 -m harness.weekly_review'

k3s-claude-status:
	@kubectl $(IN_CANVAS) -- $(K3S_CLAUDE) auth status --text

# Tests the connections and lists the waiting tasks. Changes nothing.
k3s-notion-check:
	@kubectl $(IN_HELPER) -- sh /opt/harness-helper/run.sh --check

# Lets the cluster take tasks from Notion. Pauses the Hetzner server first, or
# both would take the same task. Looks for the server itself, because a destroy
# that fails halfway drops the outputs and leaves the server running.
k3s-notion-resume: k3s-notion-check
	@if [ ! -f infra/tf/terraform.tfstate ]; then \
		[ "$(HETZNER)" = none ] || { \
			echo "This folder has no record of the Hetzner server (infra/tf/terraform.tfstate), so nothing changed. If you never had one, add HETZNER=none."; exit 1; }; \
		echo "Found no Hetzner server to pause."; exit 0; \
	fi; \
	resources=$$($(TF) state list) || { \
		echo "Couldn't check for a Hetzner server, so nothing changed."; exit 1; }; \
	if ! echo "$$resources" | grep -q '^hcloud_server\.host'; then \
		echo "Found no Hetzner server to pause."; exit 0; \
	fi; \
	ip=$$($(TF) output -raw server_ip) && [ -n "$$ip" ] || { \
		echo "The Hetzner server still exists, but Terraform lost its address, so nothing changed. If make destroy failed, run it again first."; exit 1; }; \
	$(SSH) 'sudo rm -f $(NOTION_SWITCH)' || { \
		echo "Couldn't pause the Hetzner server, so the cluster stays as it was."; exit 1; }; \
	echo "Paused on the Hetzner server."
	@kubectl $(IN_HELPER) -- touch $(NOTION_SWITCH)
	@echo "On. The cluster checks Notion every 30 seconds."

# The same as notion-pause, on the cluster
k3s-notion-pause:
	@kubectl $(IN_HELPER) -- rm -f $(NOTION_SWITCH)
	@echo "Paused."

# Deletes the DNS record, then OpenHands and its files on the node
k3s-destroy:
	@echo "This deletes every conversation, the Claude login and any work not pushed to GitHub."
	@read -p "Type openhands-k3s to delete them: " name; [ "$$name" = "openhands-k3s" ]
	@$(K3S_LOGIN); $(K3S_TF) init -input=false && $(K3S_TF) destroy
	kubectl delete namespace openhands
