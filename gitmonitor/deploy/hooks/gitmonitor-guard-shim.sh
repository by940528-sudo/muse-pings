#!/usr/bin/env bash
# Git 监控守护薄壳（注册进钩子运行时的稳定脚本）：逻辑在克隆
# gitmonitor/deploy/hooks/gitmonitor-guard.sh，随仓更新。
# 逻辑缺失只 wake 报告，不从 git 历史/封装包恢复旧逻辑——
# 去中心化后旧中心逻辑恢复即复活（2026-12-26 实证）。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"
CLONE="${GITMONITOR_CLONE:-}"
if [ -z "$CLONE" ]; then
  for c in "$HOME/workspace/team-next/muse-pings" "$HOME/workspace/muse-pings"; do
    [ -e "$c/.git" ] && CLONE="$c" && break
  done
  CLONE="${CLONE:-$HOME/workspace/muse-pings}"
fi
LOGIC="$CLONE/gitmonitor/deploy/hooks/gitmonitor-guard.sh"
if [ -s "$LOGIC" ] && bash -n "$LOGIC" 2>/dev/null; then
  exec bash "$LOGIC"
fi
wake "gitmonitor guard logic missing" '{"faults":["guard_logic_missing"],"reason":"守护逻辑缺失：拉 muse-pings 克隆到 origin/main 后重试，不要恢复旧中心逻辑"}'
