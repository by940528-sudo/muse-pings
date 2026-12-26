#!/usr/bin/env bash
# muse-pings v2 调度单轮：先同步 board 专用检出，再跑 sched 到期作业。
# 板面同步失败时大声记日志、用上次同步的板面继续本轮（板面坏数据
# 由 publish 内部的失败语义拦下，整轮不发、旧产出保留）。
set -uo pipefail
cd /home/hatch/workspace/pings2
BOARD_WT=/home/hatch/workspace/pings2/board-checkout
if git -C "$BOARD_WT" fetch --quiet origin board \
   && git -C "$BOARD_WT" reset --hard --quiet origin/board; then
  :
else
  echo "pings2-sched: board checkout sync failed; using last synced board" >&2
fi
exec python3 sched.py run --registry deploy/jobs-prod.json \
  --ledger state/sched-ledger.json
