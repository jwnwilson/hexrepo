# Pi Roam

Runs [Pi Roam](https://docs.earendil.com/pi/latest/roam) on the home K3s cluster at `https://roam.jwnwilson.co.uk`, to [compare](COMPARISON.md) with [OpenHands](../openhands/README.md). Pi Roam is a server from the makers of the Pi coding agent. You use it from a browser or phone, and work carries on when you close the page.

```
You -> tunnel -> ingress-nginx -> login (oauth2-proxy and Auth0) -> Pi Roam -> Claude
```

It has its own namespace, `pi-roam`, so you can delete it without touching OpenHands. They share the Auth0 application, the GitHub App and `desktop-worker-01`.

## Set up

Run everything from this folder. You need the OpenHands settings (`../openhands/.env.host` and `github-app.pem`), and a `kubectl` that reaches the cluster.

1. **Image.** GitHub Actions publishes it when a change reaches `main`.
   1. After the first time, make the package public: on GitHub, open your profile, then **Packages > pi-roam > Package settings > Change visibility**. It holds no secrets.
   2. Copy the digest from the end of the workflow's `publish` job to `infra/app/kustomization.yaml`, after the version: `newTag: 1.12.0@sha256:...`. `make deploy` refuses to run without it.
2. **Settings.** Run `make setup`. It creates `.env.roam` from the OpenHands settings.
3. **Claude.** In the [Claude Console](https://platform.claude.com/), create a workspace called `pi-roam` with a monthly spending limit, then an API key in it. Copy the key and run `make secret NAME=ANTHROPIC_API_KEY`. Use is billed on top of any Claude plan, and the agent can read the key, so the limit matters.
4. **Auth0.** On the application's **URLs** tab, add `https://roam.jwnwilson.co.uk/oauth2/callback` next to the others.
5. **DNS.** Run `make apply`. It shows the plan and asks first.
6. **Install.** Run `make deploy`, then `make verify`. Every line must say `ok`.
7. **Sign in.** Run `make login-link`. Log in with Auth0 first, then open the link in the same browser. It works once, for 10 minutes. To add your phone, use **Your settings > Sign-ins and security** in Pi Roam.

Put repositories in `/home/pi/projects`. It is the only folder that the agent's Docker can also see.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Create `.env.roam` and list what is left to do |
| `make secret NAME=...` | Save the clipboard as a setting, without showing it |
| `make plan`, `make apply` | Show or make the DNS record |
| `make deploy` | Install or update. Only restarts Pi Roam if something changed |
| `make verify` | Check the login and the agent's limits |
| `make login-link` | Print a one-time link that signs a browser in as the owner |
| `make status`, `make logs`, `make shell` | Look at the running pods |
| `make image`, `make check-image` | Build the image here and test it |
| `make test`, `make lint` | Check this code. Needs no accounts |
| `make destroy` | Delete the DNS record, Pi Roam and all its files |

After `make destroy`, remove the Auth0 URL, the Console key and the GitHub package by hand.

## What to know

- **There are no backups.** Files live on the node's own disk. Push work to GitHub, and keep a copy of `.env.roam` and `infra/tf/terraform.tfstate`.
- **Why an API key?** Pi Roam can also sign in with a Claude plan, but [Anthropic doesn't permit](https://code.claude.com/docs/en/legal-and-compliance) other apps to offer that.
- **The agent runs as the same user as Pi Roam.** It can read the Claude key, its GitHub token and Pi Roam's own data. The spending limit, the one-hour token and the network block limit the damage.
- **Plugins run inside the server**, with all its access. Read one before you add it.
- **Upgrading** can convert the data with no way back. Change the version in `image/Dockerfile`, `Makefile`, `scripts/check-image.sh` and `infra/app/kustomization.yaml`.
- **Install only `@earendil-works/pi-roam`** from npm. The package called plain `pi-roam` is somebody else's.
- Docker can't limit the memory of single containers, only of all of them together (4 GB).

## When something goes wrong

| Problem | What to do |
|---|---|
| `roam-0` stays at `Init:0/1` | Its `guard` can't confirm that the home network is blocked. Run `kubectl get networkpolicy -n pi-roam` |
| `roam-0` can't download its image | The GitHub package isn't public yet |
| The page keeps trying to reconnect | The Auth0 login lasts a week. Reload the page to log in again |
| Pi Roam asks you to sign in | Run `make login-link` |
| Claude doesn't answer | The key is wrong or has reached its limit. Check the Console. To replace it, run `make secret NAME=ANTHROPIC_API_KEY`, then `make deploy` |
| The agent can't push | Run `make logs` and look for `Kept the previous token` |
| The browser warns about the certificate | See [Run it on K3s](../openhands/README.md#run-it-on-k3s). Don't keep forcing a retry |
