#!/usr/bin/env bash
# muse-pings v2 调度单轮：先自同步代码与 board 检出，再跑 sched。
# 代码自愈：main 上推的修复必须自己到达本机 pings2 拷贝——只同步
# board 不同步代码，等于修复推了也不生效（2026-12-26 publish 停摆
# 无人救的根因之一）。同步失败大声记日志、用旧代码继续本轮。
set -uo pipefail
cd /home/hatch/workspace/pings2
if [ -z "${PINGS2_SYNCED:-}" ]; then
  CLONE="${PINGS2_CLONE:-/home/hatch/workspace/muse-pings}"
  # 镜像同步不是覆盖解包：先解到临时目录，再 mirror 到 pings2，
  # 源头删掉的旧文件一并删（state/、board-checkout/ 白名单保留）。
  # 临时目录必须建在目标外（同级同文件系统）：建在目标内则
  # mirror 的「目标不许包含源」安全检查必拒、每轮回退旧代码。
  SYNC_TMP=$(mktemp -d /home/hatch/workspace/.pings2-sync.XXXXXX)
  SYNC_ERR=$(mktemp /home/hatch/workspace/.pings2-sync-err.XXXXXX)
  if git -C "$CLONE" fetch --quiet origin main 2>"$SYNC_ERR" \
     && git -C "$CLONE" archive origin/main v2 \
        | tar -x --strip-components=1 -C "$SYNC_TMP" 2>>"$SYNC_ERR" \
     && python3 "$SYNC_TMP/mirror.py" \
          --preserve state --preserve board-checkout \
          "$SYNC_TMP" /home/hatch/workspace/pings2 2>>"$SYNC_ERR"; then
    PINGS2_CLONE="$CLONE" python3 "$SYNC_TMP/mirror.py" \
      --sync-status /home/hatch/workspace/pings2 ok >/dev/null || true
  else
    echo "pings2-sched: code sync failed; using local copy" >&2
    cat "$SYNC_ERR" >&2
    # 失败结论落固定状态文件，自检脚本读它判读，不靠翻日志。
    # mirror.py 可能不在本地旧拷贝里，用克隆里的现行版写。
    PINGS2_CLONE="$CLONE" python3 "$CLONE/v2/mirror.py" \
      --sync-status /home/hatch/workspace/pings2 fail "$SYNC_ERR" \
      >/dev/null || true
  fi
  rm -rf "$SYNC_TMP" "$SYNC_ERR"
  # 脚本自身可能已被同步替换：重 exec 新版再继续，避免 bash
  # 按旧偏移读新文件。
  PINGS2_SYNCED=1 exec "$0" "$@"
fi
BOARD_WT=/home/hatch/workspace/pings2/board-checkout
if git -C "$BOARD_WT" fetch --quiet origin board \
   && git -C "$BOARD_WT" reset --hard --quiet origin/board; then
  :
else
  echo "pings2-sched: board checkout sync failed; using last synced board" >&2
fi
exec python3 sched.py run --registry deploy/jobs-prod.json \
  --ledger state/sched-ledger.json
