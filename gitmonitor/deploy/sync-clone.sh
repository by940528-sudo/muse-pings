#!/usr/bin/env bash
# Pre-round self-heal for the collector's clone (2026-12-23): fetch
# origin and fast-forward HEAD to origin/main when the working tree
# is clean and a fast-forward is possible. Anything else -- dirty
# tree, diverged history, fetch failure -- is left untouched: the
# round then reports collector_code_stale and the guard escalates,
# which is the intended path for states a machine must not resolve
# on its own. Always exits 0 so a sync problem never blocks a round.
set -uo pipefail
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLONE="${GITMONITOR_CLONE:-$(cd "$DEPLOY_DIR/../.." && pwd)}"
cd "$CLONE" 2>/dev/null || exit 0
export GIT_TERMINAL_PROMPT=0
git -c "safe.directory=$CLONE" fetch --quiet origin main 2>/dev/null || exit 0
[ -z "$(git -c "safe.directory=$CLONE" status --porcelain --untracked-files=no 2>/dev/null)" ] || exit 0
if [ "$(git rev-parse HEAD 2>/dev/null)" != "$(git rev-parse origin/main 2>/dev/null)" ] \
   && git merge-base --is-ancestor HEAD origin/main 2>/dev/null; then
  git merge --ff-only --quiet origin/main 2>/dev/null || true
fi
exit 0
