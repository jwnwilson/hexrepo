# Set up a cluster on a rented server

This guide takes you from nothing to agents that turn Notion tasks into pull requests on your own repository. It uses one server at Scaleway or [Azure](#on-azure), a domain of yours, and Auth0 for signing in. You need no knowledge of this repo.

```
People ------------> 443 -> Traefik -> Auth0 login -> Pi Roam -> sandboxes, where the agents work
                                    -> Auth0 login -> previews of their work
Your addresses ----> 443 -> Rancher, to look after the cluster
               ----> 22 and 6443, for the scripts
```

| | |
|---|---|
| **Time** | About half a day, most of it accounts. Do the domain a day early |
| **Cost** | The server is about €2.90 a day, billed by the hour ([prices](https://www.scaleway.com/en/pricing/elastic-metal/)), plus what Claude uses. It stops when you run `make down` |
| **Size** | 6 cores and 32 GB, enough for two or three sandboxes |

Run every command from `projects/raspberry_kube`, unless a step says otherwise. Commands that cost money or delete something show what they do and ask first. All of them are safe to run again.

## 1. Before you start

Ask your organisation about three things: sending its code to Claude, installing a GitHub App and a Notion connection, and using this repo, which its [licence](../../../LICENSE) only allows with the owner's permission.

On a Mac:

```bash
brew install kubectl helm uv jq gh hashicorp/tap/terraform
```

You also need Docker running, and an SSH key. `ssh-keygen -t ed25519` makes one.

Your repository's main branch must be called `main`.

## 2. Accounts

1. **Scaleway.** Create a project for this, and [an API key](https://www.scaleway.com/en/docs/iam/how-to/create-api-keys/) that reaches only that project, with `ElasticMetalFullAccess`, `DomainsDNSFullAccess` and `SSHKeysFullAccess`. Set a billing alert.
2. **Domain.** Choose one that nothing else uses, or a subdomain such as `agents.example.org`. Add it in Scaleway under **Domains and DNS** as an external domain, and change its name servers where you bought it. To manage DNS yourself instead, use `DNS=manual` below.
3. **Auth0.** Create a tenant only for this.
   1. Under **Authentication**, turn sign-ups off, and keep only the connections that your people use.
   2. Create an application of the type **Machine to Machine**, for the Auth0 Management API, with only these permissions: `read:clients`, `create:clients`, `update:clients`, `delete:clients`, `read:client_keys` and `read:tenant_settings`.
4. **Claude.** In the [Console](https://platform.claude.com/), create a workspace with a monthly limit, and a key in it. Agents can read this key, so the limit matters.

## 3. Describe the target

```bash
mkdir -p ~/clusters
cp -R targets/example ~/clusters/acme
cd ~/clusters/acme
rm inventory.yaml
cp accounts.env.example accounts.env
chmod 600 accounts.env
```

Keep that folder private, and out of any public place. Besides your keys, it will hold the cluster's login and what Terraform made. **Without it, `make down` can't delete the server.**

1. Fill in `accounts.env`.
2. In `target.env`, change every value. For this guide:

   | Setting | Value |
   |---|---|
   | `PROVIDER`, `DNS` | `scaleway` |
   | `AUTH` | `auth0` |
   | `ADMIN_ADDRESSES` | Where you work, such as `203.0.113.7/32`. `curl -4 https://ifconfig.me` shows yours |
   | `CERTIFICATES` | `test` for now |

3. If your SSH key isn't `~/.ssh/id_ed25519.pub`, add `SSH_KEY=~/.ssh/<file>.pub`.
4. Optional: another server or zone goes in `server.tfvars`, and a DNS zone above your domain in `dns.tfvars`. Their names are in [server/scaleway](../infra/tf/server/scaleway/variables.tf) and [dns/scaleway](../infra/tf/dns/scaleway/main.tf).

## 4. Connect GitHub

1. Somebody who owns the organisation creates a GitHub App, as in [these steps](../../openhands/README.md#4-github-what-the-agent-can-reach), and installs it **only on your repository**. Stop after saving the key, and save it as `github-app.pem` in the target's folder.
2. Protect `main`: pull requests only, with at least one review and passing checks. Don't let the App bypass it.
3. Add an `AGENTS.md` to the repository: how to install, run, test and preview it, and what agents must not touch. Nothing else here matters more for the quality of their work.

## 5. Pi Roam's settings

From `projects/pi_roam`:

1. Run `make setup TARGET=~/clusters/acme`. It creates `.env.roam` in the target's folder.
2. Open that file and fill in `ALLOWED_EMAIL`, with your own address first, `ACME_EMAIL`, `GITHUB_APP_ID` and `GITHUB_APP_INSTALLATION_ID`. Leave the Auth0 lines: the next step fills them in.
3. Copy the Claude key, then run `make secret NAME=ANTHROPIC_API_KEY TARGET=~/clusters/acme`.

## 6. Build it

```bash
make up TARGET=~/clusters/acme
```

It makes the login, checks every setting, then asks before it orders the server. **Costs start there.** Installing the server's system can take up to an hour. The rest takes about 20 minutes.

If it stops, read the last lines, fix that and run it again. A server that was ordered costs money from then on, also if its installation failed. Then:

1. Run `make verify TARGET=~/clusters/acme`. Every line must say `ok`, except that browsers don't trust the test certificates yet.
2. Set `CERTIFICATES=real`, then run `make up` and `make verify` again. Let's Encrypt gives five real ones a week for the same names, so don't switch back and forth.
3. From a phone that isn't on your network, open `https://roam.<domain>`, which must ask you to sign in, and `https://rancher.<domain>`, which must refuse you.

## 7. Sign in

**Pi Roam:** open `https://roam.<domain>` and sign in with the first address in `ALLOWED_EMAIL`. You are its owner. Choose a default model for new sessions.

**Rancher:**

1. Copy its first password, then open `https://rancher.<domain>` and choose a new one. Keep that in a password manager, for when Auth0 is down.

   ```bash
   TARGET=~/clusters/acme scripts/on-target.sh kubectl get secret -n cattle-system bootstrap-secret -o go-template='{{.data.bootstrapPassword|base64decode}}' | pbcopy
   ```

2. Open **Users & Authentication > Auth Provider > Generic OIDC**. Copy the client ID, the client secret and the issuer from `rancher-login.env` in the target's folder, and choose **Enable**.
3. Set it to allow **only authorized users**, or everybody with an account in the Auth0 tenant gets in.

## 8. Add the sandboxes

Agents should only work in sandboxes, because the Pi Roam server itself holds the Claude key and the Notion token.

1. Follow [Set up the sandboxes](../../pi_roam/README.md#set-up-the-sandboxes), with `TARGET=~/clusters/acme` after each `make` command.
2. Create a project for your repository, and do [Share a project](../../pi_roam/README.md#share-a-project) for it, also if you work alone. It turns **This device** off, so that nothing runs on the server.
3. Start a session there, and ask for one small change with a preview. It must end in a pull request.

## 9. Connect Notion

1. Create the **Agent tasks** database, with the columns in [this list](../../openhands/README.md#8-start-tasks-from-notion-optional), including **Sandbox** and **Owner**. Leave out the parts about OpenHands.
2. Add a view for this cluster. Two clusters must never share one, or both take the same tasks.
3. Create a connection that can open only that database and can't read email addresses.
4. From `projects/pi_roam`, save each value with `make secret NAME=... TARGET=~/clusters/acme`: `NOTION_TOKEN`, `NOTION_DATABASE_ID` and `NOTION_VIEW_ID`.
5. Run `make deploy`, `make notion-check` and `make notion-resume`, each with the same `TARGET`.

Then write a small, real task and set it to **To Do**. An agent takes it within a few minutes, asks if something is unclear, shows a preview and opens a pull request.

**A person merges it on GitHub**, and the task then goes to **Done** by itself. Commenting "approve" on the task doesn't merge anything here: that is only for the home cluster.

## Look after it

Each with `TARGET=~/clusters/acme`. The first four run here, the last two in `projects/pi_roam`.

| To | Run |
|---|---|
| See whether everything works | `make verify` |
| Update it, after `git pull` or a changed setting | `make up` |
| Save Pi Roam's sessions, settings and projects | `make backup`. It stops Pi Roam for a minute or two, and saves to `~/cluster-backups` |
| Put a copy back | `make restore FILE=...` |
| Read Pi Roam's log | `make logs` |
| Stop new tasks | `make notion-pause` |

- **A backup holds secrets**, so keep it as private as the target's folder. It doesn't include Rancher's users, which you would add again, or the sandboxes.
- **Nothing makes backups by itself.** There is one server, so if it breaks, you lose what you didn't save or push to GitHub.
- **Your address changed?** Change `ADMIN_ADDRESSES` and run `make up`, from an address that the old list allows. If you can't, use the server's remote console in Scaleway to run `nft delete table inet agents_firewall`, then run `make up`.

## Remove it

```bash
make down TARGET=~/clusters/acme
```

It deletes the server first, then the DNS records and the Auth0 applications, and asks each time. **Then look in Scaleway's console that no server is left**, because that is what costs money. Delete the GitHub App, the Notion connection, the Claude key and the Scaleway key yourself.

## On Azure

The same steps, with these differences:

| Step | On Azure |
|---|---|
| **Cost** | About €6.90 a day in West Europe: €6.20 for the server, and the rest for its disk and address ([prices](https://azure.microsoft.com/en-us/pricing/calculator/)). Traffic out above 100 GB a month is extra |
| **Size** | 4 cores and 32 GB |
| **Programs** | `brew install azure-cli` too |
| **Account** | A subscription where you are **Contributor** or **Owner**, with a budget alert. Run `az login`, then put the ID that `az account show --query id -o tsv` prints in `accounts.env`, as `ARM_SUBSCRIPTION_ID`. It needs no other key |
| **Quota** | In the portal, under **Quotas > Compute**, `Standard EASv5 Family vCPUs` must allow 4 in your region. New subscriptions often start lower, and a request can take a day |
| **Settings** | `PROVIDER=azure`. For DNS, `scaleway` still works if it manages your domain. Otherwise `manual` shows the records to make |
| **Another region or size** | In `server.tfvars`: see [server/azure](../infra/tf/server/azure/variables.tf). Only for a new server. To change the size or grow the disk later, use the portal: it restarts the server. Another region needs `make down` first |
| **Your address changed** | Azure's own firewall uses `ADMIN_ADDRESSES` too, and `make up` updates it first, from anywhere. If the server still refuses you, run that `nft` command in the portal, under **Run command > RunShellScript** |
| **Remove it** | Everything is in the resource group `<target's name>-cluster`. Check in the portal that it is gone. `make down` stops if you put something else in it |

**Switching off the server in the portal** stops most of its cost, but not that of the disk and address. It must say `Stopped (deallocated)`. Start it there too: `make up` doesn't.

**If you deleted the server in the portal**, delete `known_hosts` in the target's folder before `make up`. The new server has the same address but another key, which SSH refuses.

## Use another provider

Everything above the server is the same for all of them. A new provider needs one folder, [infra/tf/server](../infra/tf/server)`/<name>`, with the same three outputs as the others:

| Output | What it is |
|---|---|
| `address` | The server's public address |
| `ssh_user` | Who signs in, and may use `sudo` without a password |
| `blocked_addresses` | What agents must not reach besides the server itself, such as the provider's internal services |

- It gets the variables `name`, `ssh_public_key` and `admin_addresses`, and `exists`, which is true once it has made a server. Leave out what it doesn't need.
- Name the machine itself `server`, as in `resource "..." "server"`, and nothing else, and include `backend "local" {}`. The scripts refuse a folder without the second.
- Run `terraform init -backend=false` in it once, and commit the `.terraform.lock.hcl` that makes.

Then set `PROVIDER=<name>`. DNS and logins work the same way, in `infra/tf/dns` and `infra/tf/auth`. `make tf-test` and OpenHands' tests check each folder.

If the provider's own firewall blocks ports, open 80 and 443 for everybody, and 22 and 6443 for `admin_addresses`. If the server only knows a private address, add its public one to `blocked_addresses`.
