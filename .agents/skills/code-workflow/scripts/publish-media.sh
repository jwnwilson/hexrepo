#!/bin/bash
# Uploads images for a pull request and prints Markdown for its description.
#
#   bash publish-media.sh <file>...
#
# GitHub has no command for attaching images, so they go on a separate branch,
# pr-media, which is never merged. Your branch and working files aren't touched.
set -euo pipefail

BRANCH=pr-media
REMOTE=${REMOTE:-origin}
ATTEMPTS=3

[[ $# -gt 0 ]] || { echo "Usage: publish-media.sh <file>..." >&2; exit 2; }
for file in "$@"; do
  [[ -f "$file" ]] || { echo "No such file: $file" >&2; exit 2; }
done

folder=$(git branch --show-current)
[[ -n "$folder" ]] || { echo "Check out the pull request's branch first" >&2; exit 2; }
repo=${REPO:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}

index=$(mktemp -d)
trap 'rm -rf "$index"' EXIT
export GIT_INDEX_FILE="$index/index"

# Prints the new commit
commit_files() {
  local parent file blob tree
  parent=$(git ls-remote "$REMOTE" "refs/heads/$BRANCH" | cut -f1)
  if [[ -n "$parent" ]]; then
    git fetch --quiet --no-tags "$REMOTE" "$parent"
    git read-tree "$parent"
  else
    git read-tree --empty
  fi
  for file in "$@"; do
    blob=$(git hash-object -w "$file")
    git update-index --add --cacheinfo "100644,$blob,$folder/$(basename "$file")"
  done
  tree=$(git write-tree)
  git commit-tree "$tree" ${parent:+-p "$parent"} -m "chore: add images for $folder"
}

for ((attempt = 1; ; attempt++)); do
  commit=$(commit_files "$@")
  # Refused if another agent pushed first. Start again from its commit.
  if git push --quiet "$REMOTE" "$commit:refs/heads/$BRANCH"; then break; fi
  ((attempt < ATTEMPTS)) || { echo "Could not push to $BRANCH" >&2; exit 1; }
done

for file in "$@"; do
  name=$(basename "$file")
  echo "![${name%.*}](https://github.com/$repo/blob/$commit/$folder/$name?raw=true)"
done
