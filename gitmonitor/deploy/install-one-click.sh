#!/usr/bin/env bash
# Git 监控一键安装：空间源码 + 数据 + 钩子，一处封装。
# 用法: ./install-one-click.sh [--prefix DIR] [--dry-run]
#
# 部署 home 由克隆位置推导、不用调用方 HOME（与 install.sh 同
# 口径，by940528-sudo/muse-ops#928）：sudo 上下文 HOME=/root
# 时照调用方 HOME 落钩子/数据目录会生成 /root 下的空部署。
# GITMONITOR_HOME 可显式覆写；推导不出且调用方 HOME=/root 而
# 克隆不在 /root 下时拒绝（exit 2），不静默渲染到 /root。
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# 仓内布局脚本在 <clone>/gitmonitor/deploy/；打包布局脚本在
# 包根（包根含 gitmonitor/、data/、hooks/）。两种都认。
if [ -f "$SCRIPT_DIR/install.sh" ]; then
  ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
else
  ROOT="$SCRIPT_DIR"
fi
PREFIX=""; DRY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2;;
    --dry-run) DRY="--dry-run"; shift;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done
# 与 install.sh resolve_home_dir 同口径：克隆在
# <home>/workspace/<name> 时取祖父，更深 checkout 取首个
# /workspace/ 前缀，其次非 root SUDO_USER 的 passwd home，
# 最后调用方 HOME（/root 与克隆位置不一致时拒绝）。
resolve_home_dir() {
  if [ -n "${GITMONITOR_HOME:-}" ]; then
    printf '%s' "$GITMONITOR_HOME"; return 0
  fi
  local candidate="" parent="${ROOT%/*}"
  if [ "${parent##*/}" = workspace ]; then
    candidate="${parent%/*}"
  fi
  if [ -z "$candidate" ]; then
    case "$ROOT" in
      */workspace/*) candidate="${ROOT%%/workspace/*}" ;;
    esac
  fi
  if [ -n "$candidate" ]; then
    printf '%s' "$candidate"; return 0
  fi
  if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then
    candidate="$(getent passwd "$SUDO_USER" 2>/dev/null | cut -d: -f6 || true)"
    if [ -n "$candidate" ]; then
      printf '%s' "$candidate"; return 0
    fi
  fi
  if [ -n "${HOME:-}" ] && { [ "$HOME" != /root ] || case "$ROOT" in /root/*) true;; *) false;; esac; }; then
    printf '%s' "$HOME"; return 0
  fi
  return 1
}
if ! HOME_DIR="$(resolve_home_dir)" || [ -z "$HOME_DIR" ]; then
  echo "install-one-click.sh: cannot derive the deployment home from clone $ROOT (caller HOME=${HOME:-<unset>}); refusing to install under the caller's HOME -- set GITMONITOR_HOME" >&2
  exit 2
fi
# 钉住子进程 HOME：install.sh 与钩子注册都按推导 home 落。
export HOME="$HOME_DIR"
echo "== Git 监控一键安装 =="
echo "包根: $ROOT"
echo "部署 home: $HOME_DIR"
# 1) 部署单元（install.sh 幂等渲染）
if [ -n "$PREFIX" ]; then
  bash "$ROOT/gitmonitor/deploy/install.sh" --prefix "$PREFIX" $DRY
else
  bash "$ROOT/gitmonitor/deploy/install.sh" $DRY
fi
# 2) 数据文件就位检查
for f in team-quota-data.jsonl team-usage-history.jsonl intervention-series.json; do
  test -s "$ROOT/data/$f" && echo "data ok: $f" || { echo "data missing: $f" >&2; exit 1; }
done
test -s "$ROOT/payload.json" && echo "data ok: payload.json"
# 3) 空间源码就位检查
test -d "$ROOT/gitmonitor/space" && echo "space source ok: gitmonitor/space"
echo "== 完成：空间源码在 gitmonitor/space，数据在 data/ 与 payload.json，钩子见 deploy/MANIFEST.md =="
# 4) 守护钩子注册（无 systemd 时钩子自查快照过期唤醒刷新）
if [ -z "$DRY" ] && [ -z "$PREFIX" ]; then
  mkdir -p "$HOME_DIR/hooks/scripts" "$HOME_DIR/hooks/definitions"
  cp "$ROOT/hooks/gitmonitor-guard.sh" "$HOME_DIR/hooks/scripts/gitmonitor-guard.sh"
  cp "$ROOT/hooks/gitmonitor-guard.json" "$HOME_DIR/hooks/definitions/gitmonitor-guard.json"
  chmod +x "$HOME_DIR/hooks/scripts/gitmonitor-guard.sh"
  mkdir -p "$HOME_DIR/workspace/gitmonitor-host/data"
  echo "guard hook installed: gitmonitor-guard (60s 自查)"
else
  echo "guard hook: hooks/gitmonitor-guard.sh + .json（dry-run/prefix 跳过注册）"
fi
