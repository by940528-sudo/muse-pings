#!/usr/bin/env bash
# muse-pings v2 调度单轮。同步就一句话：把旧的删掉，把新的安上
# （state/、board-checkout/ 及 board/stamps/world 检出是本机数据，保留）。拉不到新版就
# 大声记日志、用旧代码继续本轮，不删。
set -uo pipefail
RUNTIME=/home/hatch/workspace/pings2
cd "$RUNTIME" || { echo "pings2-sched: runtime 不存在 $RUNTIME" >&2; exit 1; }
if [ -z "${PINGS2_SYNCED:-}" ]; then
  CLONE="${PINGS2_CLONE:-/home/hatch/workspace/muse-pings}"
  TMP=$(mktemp -d /home/hatch/workspace/.pings2-new.XXXXXX)
  if timeout 120 git -C "$CLONE" fetch --quiet origin main \
     && git -C "$CLONE" archive origin/main v2 \
        | tar -x --strip-components=1 -C "$TMP" \
     && [ -f "$TMP/sched.py" ] && [ -f "$TMP/deploy/jobs-prod.json" ] \
     && python3 -m py_compile "$TMP/sched.py" "$TMP/cli.py" "$TMP/publish.py"; then
    find "$RUNTIME" -mindepth 1 -maxdepth 1 \
      ! -name state ! -name board-checkout ! -name board ! -name stamps ! -name world -exec rm -rf {} +
    cp -a "$TMP/." "$RUNTIME/"
  else
    echo "pings2-sched: 拉不到新版，用旧代码继续本轮" >&2; mkdir -p state; printf '{"degraded":"sync","at":%s}\n' "$(date +%s)" > state/sync-degraded.json
  fi
  rm -rf "$TMP"
  # 脚本自身可能已被换新：重 exec 新版再继续。
  PINGS2_SYNCED=1 exec "$0" "$@"
fi
BOARD_WT=/home/hatch/workspace/pings2/board-checkout
timeout 120 git -C "$BOARD_WT" fetch --quiet origin board \
  && git -C "$BOARD_WT" reset --hard --quiet origin/board \
  || { echo "pings2-sched: board 检出同步失败，用上次的板" >&2; mkdir -p state; printf '{"degraded":"board","at":%s}\n' "$(date +%s)" > state/sync-degraded.json; }
exec python3 sched.py run --registry deploy/jobs-prod.json \
  --ledger state/sched-ledger.json
