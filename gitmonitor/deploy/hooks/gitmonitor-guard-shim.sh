#!/usr/bin/env bash
# Git 监控守护薄壳（注册进钩子运行时的稳定脚本，永不改版）：
# 逻辑在克隆 gitmonitor/deploy/hooks/gitmonitor-guard.sh，随仓更新；
# 只拷盘上文件不更新注册会被运行时同步覆盖回旧版（2026-12-24
# 快照 402 分钟未更新根因），故注册薄壳、逻辑走克隆。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"
CLONE="${GITMONITOR_CLONE:-$HOME/workspace/team-next/muse-pings}"
LOGIC="${GITMONITOR_LOGIC:-$CLONE/gitmonitor/deploy/hooks/gitmonitor-guard.sh}"
PKG_LOGIC="${GITMONITOR_PKG_LOGIC:-$HOME/workspace/team-next/gitmonitor-package/hooks/gitmonitor-guard.sh}"
REPO_URL="${GITMONITOR_REPO_URL:-https://github.com/by940528-sudo/muse-pings.git}"
if [ ! -f "$LOGIC" ] && [ ! -d "$CLONE/.git" ]; then
  mkdir -p "$(dirname "$CLONE")"
  git clone -q --depth 1 "$REPO_URL" "$CLONE" 2>/dev/null || true
fi
# 克隆会被 team 自动更新重置回 main 旧版，封装包可能更新：按版本标记
# 选新者执行，平局走克隆（随仓更新）。只认克隆会让未合入的自愈修复
# 永远轮不到执行（2026-12-24 单据/余量页空数据根因）。
ver_of() { grep -o 'GITMONITOR_GUARD_VERSION=[0-9]*' "$1" 2>/dev/null | head -1 | cut -d= -f2; }
CLONE_VER=0; PKG_VER=0
[ -f "$LOGIC" ] && CLONE_VER=$(ver_of "$LOGIC"); case "$CLONE_VER" in ''|*[!0-9]*) CLONE_VER=0;; esac
[ -f "$PKG_LOGIC" ] && PKG_VER=$(ver_of "$PKG_LOGIC"); case "$PKG_VER" in ''|*[!0-9]*) PKG_VER=0;; esac
if [ -f "$PKG_LOGIC" ] && [ "$PKG_VER" -gt "$CLONE_VER" ]; then exec bash "$PKG_LOGIC"; fi
if [ -f "$LOGIC" ]; then exec bash "$LOGIC"; fi
if [ -f "$PKG_LOGIC" ]; then exec bash "$PKG_LOGIC"; fi
wake "gitmonitor guard logic missing" '{"faults":["guard_logic_missing"],"reason":"守护逻辑脚本缺失且克隆失败，从 muse-pings 仓 gitmonitor/deploy/hooks/ 重装并用 hooks.update 注册薄壳"}'
