#!/bin/bash
# Checks that a release of OpenHands still has what our Apps rely on.
set -euo pipefail
fork=$(dirname "$0")/../src/harness/claude_fork.py

version=${1:-}
if [[ -z "$version" ]]; then
  echo "Say which release to check: make check-canvas VERSION=1.60.0" >&2
  exit 1
fi

release=$(mktemp -d)
trap 'rm -rf "$release"' EXIT
tested=$(sed -n 's/^TESTED_VERSION = "\(.*\)"$/\1/p' "$fork")
cd "$release"
if ! archive=$(npm pack --silent "@openhands/agent-canvas@$version"); then
  echo "Couldn't download $version." >&2
  exit 1
fi
tar -xzf "$archive"

failed=0
check() { # name, pattern
  if grep -rqE --include='*.js' -- "$2" package/build; then
    echo "ok    $1"
  else
    echo "FAIL  $1"
    failed=1
  fi
}

check "message box" 'interactive-chat-box'
# Its name is built from who sent the message
check "agent messages" '\$\{[A-Za-z_$]+\}-message'
check "settings link in the sidebar" 'backend-selector-settings-link'
check "settings link in the narrow sidebar" 'collapsed-settings-link'
check "Replies tab" 'registerConversationPanel'
check "task board page" 'registerPage'
check "following a conversation" 'watch needs a listener'
check "image access" '/api/auth/workspace-session'
check "changed files" '/api/git/changes'
check "file comparison" '/api/git/diff'

# Forking changes the server's own code, so another version has to be tried first
if grep -qF "\"agentServer\": \"$tested\"" package/config/defaults.json; then
  echo "ok    forking"
else
  echo "FAIL  forking: tested only with server $tested. See the README"
  failed=1
fi
exit "$failed"
