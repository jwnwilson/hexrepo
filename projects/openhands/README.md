# OpenHands

Runs [OpenHands Agent Canvas](https://github.com/OpenHands/OpenHands) on one Hetzner server, behind an Auth0 login.

```
You -> Traefik (HTTPS) -> oauth2-proxy (Auth0, one allowed email) -> Agent Canvas
```

## How it is kept safe

- Only ports 443 and 22 are open. SSH accepts your key only, with passwords and root login off.
- OpenHands runs as `agent`, which has no root access and its own rootless Docker.
- Login secrets and the GitHub App's key are in `/etc/harness`, which only root can read.
- The agent gets a GitHub token that lasts an hour and only covers the repositories in `GITHUB_REPOSITORIES`. A root job renews it every 30 minutes.
- The server has no AWS credentials. Terraform uses your own AWS login, on your computer, to manage one DNS record.

The agent does have internet access and can read its own GitHub token and model key. Give the model key a spending limit.

## First-time set-up

1. Copy `.env.host.example` to `.env.host` and `infra/tf/terraform.tfvars.example` to `infra/tf/terraform.tfvars`, and fill them in.
2. In Auth0, create a **Regular Web Application**:
   - Allowed callback URL: `https://<UI_HOST>/oauth2/callback`
   - Turn off sign-ups on every connection it uses.
3. Save the GitHub App's private key here as `github-app.pem`.
4. Run `aws login`, so Terraform can manage the DNS record. The zone must already exist in Route 53.
5. Run `make apply`. It shows the plan and asks before creating the server, which **starts billing**, and the DNS record.
6. Run `make deploy`, then `make verify`.
7. Open `https://<UI_HOST>`, log in, and enter `LOCAL_BACKEND_API_KEY` when OpenHands asks. Add your model key in its settings.

## Commands

| Command | What it does |
|---|---|
| `make test`, `make lint` | Check the code. Needs no accounts |
| `make plan`, `make apply` | Show or make server changes |
| `make deploy` | Install or update everything on the server |
| `make verify` | Check the login, open ports and the agent's limits |
| `make status`, `make logs`, `make ssh` | Look at the running server |
| `make destroy` | Delete the server and its backups |

Terraform's state is `infra/tf/terraform.tfstate`. Git ignores it, so keep a copy: without it, Terraform can't manage the existing server.
