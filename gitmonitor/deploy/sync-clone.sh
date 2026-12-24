#!/usr/bin/env bash
# Pre-round self-heal for the collector's clone: fetch origin and
# fast-forward HEAD to origin/main when the working tree is clean
# and a fast-forward is possible.
#
# Failure is loud, never swallowed (ops#928 supplement, comment
# 8008274172): every path that leaves the clone unable to sync --
# missing clone, fetch failure, dirty tree blocking a needed
# fast-forward, diverged history, fast-forward failure -- prints
# the reason (including git's own stderr) to stderr, which lands
# in the journal under systemd, and exits non-zero. The unit's
# ExecStartPre `-` prefix still lets the round run, but the
# failure is visible in the journal at the round it happens
# instead of surfacing later as collector_code_stale. States a
# machine must not resolve on its own (dirty/diverged) are left
# untouched for the guard to escalate; only the silence is gone.
# Exit 0 means: already at origin/main, ahead of it, or just
# fast-forwarded to it.
set -uo pipefail
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLONE="${GITMONITOR_CLONE:-$(cd "$DEPLOY_DIR/../.." && pwd)}"
case "$CLONE" in
  "~") CLONE="$HOME" ;;
  "~/"*) CLONE="$HOME/${CLONE#\~/}" ;;
esac

fail() {
  echo "sync-clone: $*" >&2
  exit 1
}

cd "$CLONE" || fail "cannot enter clone directory: $CLONE"
export GIT_TERMINAL_PROMPT=0
git() { command git -c "safe.directory=$CLONE" "$@"; }

git fetch --quiet origin main \
  || fail "git fetch origin main failed in $CLONE (see git error above)"

HEAD_SHA="$(git rev-parse HEAD)" \
  || fail "cannot resolve HEAD in $CLONE"
ORIGIN_SHA="$(git rev-parse origin/main)" \
  || fail "cannot resolve origin/main in $CLONE after fetch"

# Already synced, or local commits ahead of origin: nothing to do.
if [ "$HEAD_SHA" = "$ORIGIN_SHA" ]; then
  exit 0
fi
if git merge-base --is-ancestor origin/main HEAD; then
  exit 0
fi
# Behind but not fast-forwardable: diverged history.
if ! git merge-base --is-ancestor HEAD origin/main; then
  fail "clone $CLONE diverged from origin/main (HEAD $HEAD_SHA, origin/main $ORIGIN_SHA); not fast-forwarding"
fi

DIRTY="$(git status --porcelain --untracked-files=no)" \
  || fail "git status failed in $CLONE"
if [ -n "$DIRTY" ]; then
  fail "working tree in $CLONE is dirty and behind origin/main; not fast-forwarding. Dirty paths: $(printf '%s' "$DIRTY" | cut -c4- | tr '\n' ' ')"
fi

git merge --ff-only --quiet origin/main \
  || fail "git merge --ff-only origin/main failed in $CLONE (see git error above)"

NOW_SHA="$(git rev-parse HEAD)" \
  || fail "cannot resolve HEAD in $CLONE after fast-forward"
[ "$NOW_SHA" = "$ORIGIN_SHA" ] \
  || fail "fast-forward in $CLONE did not reach origin/main (HEAD $NOW_SHA, origin/main $ORIGIN_SHA)"
exit 0
