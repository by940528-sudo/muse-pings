#!/usr/bin/env bash
# Git 监控一键安装：空间源码 + 数据 + 钩子，一处封装。
# 用法: ./install-one-click.sh [--prefix DIR] [--dry-run]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PREFIX=""; DRY=""
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2;;
    --dry-run) DRY="--dry-run"; shift;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done
echo "== Git 监控一键安装 =="
echo "包根: $ROOT"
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
  mkdir -p "$HOME/hooks/scripts" "$HOME/hooks/definitions"
  cp "$ROOT/hooks/gitmonitor-guard.sh" "$HOME/hooks/scripts/gitmonitor-guard.sh"
  cp "$ROOT/hooks/gitmonitor-guard.json" "$HOME/hooks/definitions/gitmonitor-guard.json"
  chmod +x "$HOME/hooks/scripts/gitmonitor-guard.sh"
  mkdir -p "$HOME/workspace/gitmonitor-host/data"
  echo "guard hook installed: gitmonitor-guard (60s 自查)"
else
  echo "guard hook: hooks/gitmonitor-guard.sh + .json（dry-run/prefix 跳过注册）"
fi
