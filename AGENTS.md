# Instructions for agents

For any coding agent, whichever model or tool it uses. For the repo itself, start with [README.md](README.md).

## Rules that always apply

- **This repo is public.** Never commit secrets, private IP addresses, email addresses, or where a leaked key was found. That includes screenshots.
- **Ask the owner before changing anything live**: the cluster, servers, AWS, DNS or Auth0. Merging to `main` deploys the live apps, with no other approval.
- **Never print secrets**, or show the contents of `.env` files.
- **Don't run `make test`, `db`, `run` or `down` in `aipet_be`, `fastapi_admin`, `job_finder_9000` or `libs/task`**, or the root `make test_projects`. They stop and remove **every** Docker container on the computer. The `hexrepo-architecture` skill has safe commands.
- **Never merge a pull request** unless the owner asks for that one.
- Stay on the project you were asked about. Report problems elsewhere instead of fixing them.

## Retired

The owner shut these down on AWS on 2026-12-30 to save money. **Never deploy them or create their infrastructure again, by Terraform, the AWS CLI or CI, unless the owner asks for it by name.** Their code is kept to refer to, or to use again one day.

| Retired | What is left |
|---|---|
| `projects/aipet_be` | Code, tests and locked Terraform. Its database and backups are gone for good. The live game is `projects/aipet`, a separate project |
| `projects/monitor` | Code, tests and locked Terraform |
| Shared AWS network: VPC, NAT server and bastion | Locked Terraform in `infra/tf/aws/environment` |
| CodeArtifact store for `libs` | Locked Terraform in `infra/tf/aws/shared`. Projects use the libraries by path |

- **Locked** means Terraform refuses to plan or apply the folder: see its `retired.tf`. Never turn on `allow_retired_infra`, remove the lock or change `tools/ci/test_retired_infra.py` yourself. If a task seems to need it, ask the owner.
- **To use it again**, the owner runs `export TF_VAR_allow_retired_infra=true`, then the usual commands. Create the shared network first, because the others need it. It costs about $70 a month.
- `projects/fastapi_admin` and `projects/job_finder_9000` aren't deployed either. `fastapi_admin`'s Terraform stops because the shared network is gone, and `job_finder_9000`'s is invalid. Use `fastapi_admin` only as an example to copy.
- `projects/aipet_fe` is still live, but its pet no longer gets AI suggestions, because they came from `aipet_be`. That is expected.
- **ECR stays.** `infra/tf/aws/shared` inside `aipet_be` and `monitor` isn't locked: it manages image repositories the owner is keeping. Never destroy it.
- **Not everything left on AWS is a leftover.** Still in use, among others: Route 53, ECR, the static sites, `llm_training_service`'s storage, the Terraform state, and the older PDF, email and attachment APIs, whose code is in other repositories. Ask before removing anything. New backends go on the home cluster: see the `k3s` skill.

## Skills

Skills are instructions for one kind of work, in [.agents/skills](.agents/skills). Before editing, read **every matching skill in full**, including the references it tells you to read for this task. If the tool truncates a file, continue from where it stopped. Listing a file, copying it elsewhere or reading a summary does not count.

Make a checklist of the required steps before you start. For each, record **done** with evidence (command and result, link or artifact), **not applicable** with a reason, or **blocked** with the failure and who can unblock it. Keep private evidence out of public PRs. A blocked required step is not complete: keep or return the PR to draft, report the blocker, and follow the monitoring loop in `code-workflow`. Never report a PR update as successful until you have read back the published body, head commit and check status from GitHub.

| When you | Read |
|---|---|
| Change any code | [code-workflow](.agents/skills/code-workflow/SKILL.md): from the first test to a pull request that is easy to review |
| Decide where code goes, or work in `libs`, `projects`, `templates`, `tools`, `infra` or CI | [hexrepo-architecture](.agents/skills/hexrepo-architecture/SKILL.md) |
| Work in `projects/openhands` or `projects/pi_roam`, or on those servers | [openhands](.agents/skills/openhands/SKILL.md) |
| Work in `projects/raspberry_kube`, or use `kubectl`, manifests or anything on the home cluster | [k3s](.agents/skills/k3s/SKILL.md) |
| Are asked by the owner to improve the skills from recent work | [improve-skills](.agents/skills/improve-skills/SKILL.md) |

Several can apply. A change to OpenHands on the cluster needs `code-workflow`, `openhands` and `k3s`.

## Where you are running

| You are | You can |
|---|---|
| On the owner's computer | Use `kubectl` to read the cluster. Follow the `k3s` skill |
| Inside OpenHands or Pi Roam | Change files and open a pull request. On the home cluster, `kubectl` can read most things, and OpenHands can change things only in the `agent-work` namespace, on purpose. Don't look for other credentials or a way round a refusal. Say in the pull request what the owner must run |

## Adding a skill

1. Create `.agents/skills/<name>/SKILL.md`, with a `name`, and a `description` that says when to use it.
2. Link it for Claude Code, which only looks in its own folder: `ln -s ../../.agents/skills/<name> .claude/skills/<name>`.
3. Add it to the table above.

Keep facts in one place: a skill, or a project's README, with a link from the other.
