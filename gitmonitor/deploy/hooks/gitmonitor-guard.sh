#!/usr/bin/env bash
# Git 监控守护：无 systemd 定时器时钩子自查快照过期并唤醒刷新。
set -euo pipefail
source "$HATCH_HOOK_RUNTIME"
PKG="$HOME/workspace/team-next/gitmonitor-package"
WAKE="$PKG/data/guard-wake.json"
if [ -f "$WAKE" ] && jq -e '.wakes | length > 0' "$WAKE" >/dev/null 2>&1; then
  wake "gitmonitor guard wake" "$(jq -c '{wakes: .wakes}' "$WAKE")"
  exit 0
fi
GEN=$(jq -r '.generated_at // 0' "$PKG/payload.json" 2>/dev/null || echo 0)
NOW=$(date +%s)
AGE=$(( NOW - GEN ))
if [ "$AGE" -gt 900 ]; then
  wake "gitmonitor snapshot stale" "{\"faults\":[\"payload_stale\"],\"age_min\":$((AGE/60)),\"reason\":\"快照过期，重新生成 payload 与数据并发布空间 git-jian-kong，同步封装包\"}"
else
  silent "snapshot fresh" "{\"age_min\":$((AGE/60))}"
fi
