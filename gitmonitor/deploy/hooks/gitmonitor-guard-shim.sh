#!/usr/bin/env bash
# Git 监控守护薄壳（注册进钩子运行时的稳定脚本，永不改版）：
# 逻辑在克隆 gitmonitor/deploy/hooks/gitmonitor-guard.sh，随仓更新；
# 只拷盘上文件不更新注册会被运行时同步覆盖回旧版（2026-12-24
# 快照 402 分钟未更新根因），故注册薄壳、逻辑走克隆。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"

# Expand a leading ~/ in an env-supplied path (ops#1008 class:
# config/env paths written in ~/... form must not fall through).
expand_tilde() {
  case "$1" in
    "~") printf '%s' "$HOME" ;;
    "~/"*) printf '%s/%s' "$HOME" "${1#\~/}" ;;
    *) printf '%s' "$1" ;;
  esac
}
CLONE="$(expand_tilde "${GITMONITOR_CLONE:-$HOME/workspace/team-next/muse-pings}")"
LOGIC="$(expand_tilde "${GITMONITOR_LOGIC:-$CLONE/gitmonitor/deploy/hooks/gitmonitor-guard.sh}")"
PKG_LOGIC="$(expand_tilde "${GITMONITOR_PKG_LOGIC:-$HOME/workspace/team-next/gitmonitor-package/hooks/gitmonitor-guard.sh}")"
REPO_URL="${GITMONITOR_REPO_URL:-https://github.com/by940528-sudo/muse-pings.git}"
# 逻辑完整性：非空、语法过、含末尾 wake 哨兵（截断/损坏不算有逻辑）
logic_ok() { [ -s "$1" ] && bash -n "$1" 2>/dev/null && grep -q 'gitmonitor self-heal failed' "$1"; }
# 克隆在但逻辑被删/损坏（VM 轮换/同步重置）也要自愈，不能因克隆
# 目录还在就跳过：先从克隆 git 恢复该文件，恢复不了再临时重克隆
# 只取逻辑文件（不动共享克隆其他内容），都不行才落封装包/wake。
if ! logic_ok "$LOGIC"; then
  REL="${LOGIC#$CLONE/}"
  if [ -d "$CLONE/.git" ] && [ "$REL" != "$LOGIC" ]; then
    mkdir -p "$(dirname "$LOGIC")"
    git -C "$CLONE" checkout -q -- "$REL" 2>/dev/null || true
    logic_ok "$LOGIC" || { git -C "$CLONE" show "HEAD:$REL" > "$LOGIC.tmp" 2>/dev/null && mv "$LOGIC.tmp" "$LOGIC" || rm -f "$LOGIC.tmp"; }
  fi
  if ! logic_ok "$LOGIC" && [ ! -d "$CLONE/.git" ]; then
    mkdir -p "$(dirname "$CLONE")"
    git clone -q --depth 1 "$REPO_URL" "$CLONE" 2>/dev/null || true
  fi
  if ! logic_ok "$LOGIC" && [ "$REL" != "$LOGIC" ]; then
    TMP_CLONE=$(mktemp -d)
    if git clone -q --depth 1 "$REPO_URL" "$TMP_CLONE/repo" 2>/dev/null && [ -f "$TMP_CLONE/repo/$REL" ]; then
      mkdir -p "$(dirname "$LOGIC")"; cp "$TMP_CLONE/repo/$REL" "$LOGIC"
    fi
    rm -rf "$TMP_CLONE"
  fi
fi
# 克隆会被 team 自动更新重置回 main 旧版，封装包可能更新：按版本标记
# 选新者执行，平局走克隆（随仓更新）。只认克隆会让未合入的自愈修复
# 永远轮不到执行（2026-12-24 单据/余量页空数据根因）。
ver_of() { grep -o 'GITMONITOR_GUARD_VERSION=[0-9]*' "$1" 2>/dev/null | head -1 | cut -d= -f2; }
CLONE_VER=0; PKG_VER=0
[ -f "$LOGIC" ] && CLONE_VER=$(ver_of "$LOGIC"); case "$CLONE_VER" in ''|*[!0-9]*) CLONE_VER=0;; esac
[ -f "$PKG_LOGIC" ] && PKG_VER=$(ver_of "$PKG_LOGIC"); case "$PKG_VER" in ''|*[!0-9]*) PKG_VER=0;; esac
if logic_ok "$PKG_LOGIC" && [ "$PKG_VER" -gt "$CLONE_VER" ]; then exec bash "$PKG_LOGIC"; fi
if logic_ok "$LOGIC"; then exec bash "$LOGIC"; fi
if logic_ok "$PKG_LOGIC"; then exec bash "$PKG_LOGIC"; fi
wake "gitmonitor guard logic missing" '{"faults":["guard_logic_missing"],"reason":"守护逻辑脚本缺失且克隆失败，从 muse-pings 仓 gitmonitor/deploy/hooks/ 重装并用 hooks.update 注册薄壳"}'
