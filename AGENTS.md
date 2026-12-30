# Instructions for agents

For any coding agent, whichever model or tool it uses. For the repo itself, start with [README.md](README.md).

## Rules that always apply

- **This repo is public.** Never commit secrets, private IP addresses, email addresses, or where a leaked key was found. That includes screenshots.
- **Ask the owner before changing anything live**: the cluster, servers, AWS, DNS or Auth0. Never approve a waiting deploy job.
- **Never print secrets**, or show the contents of `.env` files.
- **Don't run `make test`, `db`, `run` or `down` in `aipet_be`, `fastapi_admin`, `job_finder_9000` or `libs/task`**, or the root `make test_projects`. They stop and remove **every** Docker container on the computer. The `hexrepo-architecture` skill has safe commands.
- **Never merge a pull request** unless the owner asks for that one.
- Stay on the project you were asked about. Report problems elsewhere instead of fixing them.

## Skills

Skills are instructions for one kind of work, in [.agents/skills](.agents/skills). Read the ones that match **before** you start. If your tool doesn't load them by itself, open the file.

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
