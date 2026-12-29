#!/bin/bash
# Makes sure the agent can't merge its own work: the default branch of every
# repository it can reach must need an approval. Adds a rule where that is
# missing and leaves existing rules alone. Safe to run again.
set -euo pipefail

cd "$(dirname "$0")/.."
repositories=$(./scripts/setting.sh GITHUB_REPOSITORIES)
# The agent reaches the repositories of whoever installed the App
installation=$(PYTHONPATH=src uv run --frozen python -m harness.installation .)
read -r owner app_id <<< "$installation"

# Without the last one, the agent could push to your pull request and approve that
STRICT_RULESETS='.[] | select(.type == "pull_request"
  and .parameters.required_approving_review_count >= 1
  and .parameters.dismiss_stale_reviews_on_push
  and .parameters.require_last_push_approval) | .ruleset_id'
# GitHub hides the exemptions from people who can't edit the ruleset
AGENT_IS_BOUND='.bypass_actors != null and (any(.bypass_actors[];
  (.actor_type == "Integration" and .actor_id == '"$app_id"')
  or (.actor_type == "RepositoryRole" and .actor_id != 5)) | not)'

is_protected() { # repository, branch
  local ids id bound
  ids=$(gh api "repos/$owner/$1/rules/branches/$2" --jq "$STRICT_RULESETS") || exit 1
  for id in $ids; do
    # An organization's ruleset may be unreadable, so don't rely on it
    bound=$(gh api "repos/$owner/$1/rulesets/$id?includes_parents=true" --jq "$AGENT_IS_BOUND") || continue
    if [[ "$bound" == "true" ]]; then return 0; fi
  done
  return 1
}

# Admins may skip the rule on a pull request, because nobody can approve their own
add_rule() { # repository
  gh api -X POST "repos/$owner/$1/rulesets" --input - > /dev/null << 'JSON'
{
  "name": "Agent work needs approval",
  "target": "branch",
  "enforcement": "active",
  "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
  "bypass_actors": [
    {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"}
  ],
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {
      "type": "pull_request",
      "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": false,
        "require_last_push_approval": true,
        "required_review_thread_resolution": false
      }
    }
  ]
}
JSON
}

IFS=',' read -ra names <<< "$repositories"
for name in "${names[@]}"; do
  branch=$(gh api "repos/$owner/$name" --jq .default_branch)
  if is_protected "$name" "$branch"; then
    echo "ok     $name: $branch already needs an approval"
    continue
  fi
  add_rule "$name"
  is_protected "$name" "$branch" || { echo "FAIL   $name: the rule did not take effect" >&2; exit 1; }
  echo "added  $name: $branch now needs an approval"
done
