#!/usr/bin/env bash
# Git 监控一键安装：空间源码 + 数据 + 钩子，一处封装。
# 用法: ./install-one-click.sh --host-id CODE [--primary-host CODE]
#         [--prefix DIR] [--dry-run] [--no-wait] [--wait-secs N]
# --host-id 本机成员代号（如 bai16），或环境变量 GITMONITOR_HOST_ID；
# 已有配置带 host_id 时可省。空 host_id 是旧版主发布模式，备机
# 装完会与 primary 抢发布，故无 host_id 拒绝装机（dry-run/prefix 除外）。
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
PREFIX=""; DRY=""; NO_WAIT=""; WAIT_SECS=420
HOST_ID="${GITMONITOR_HOST_ID:-}"
PRIMARY_HOST="${GITMONITOR_PRIMARY_HOST:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) PREFIX="$2"; shift 2;;
    --dry-run) DRY="--dry-run"; shift;;
    --host-id) HOST_ID="$2"; shift 2;;
    --primary-host) PRIMARY_HOST="$2"; shift 2;;
    --no-wait) NO_WAIT=1; shift;;
    --wait-secs) WAIT_SECS="$2"; shift 2;;
    *) echo "unknown arg: $1" >&2; exit 2;;
  esac
done
# 与 install.sh resolve_home_dir 同口径：克隆在
# <home>/workspace/<name> 时取祖父，更深 checkout 取首个
# /workspace/ 前缀，其次非 root SUDO_USER 的 passwd home，
# 最后调用方 HOME（/root 与克隆位置不一致时拒绝）。
resolve_home_dir() {
  if [ -n "${GITMONITOR_HOME:-}" ]; then
    case "$GITMONITOR_HOME" in
      "~") printf '%s' "$HOME" ;;
      "~/"*) printf '%s/%s' "$HOME" "${GITMONITOR_HOME#\~/}" ;;
      *) printf '%s' "$GITMONITOR_HOME" ;;
    esac
    return 0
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
# 布局判定：打包布局包根含 data/ 与 payload.json；仓内布局
# （克隆）没有，数据产物在配置 data_dir 下，装后验收读回。
if [ -d "$ROOT/data" ] || [ -f "$ROOT/payload.json" ]; then
  LAYOUT=packaged
else
  LAYOUT=repo
fi
echo "布局: $LAYOUT"
CONFIG="${GITMONITOR_CONFIG:-$HOME_DIR/.config/gitmonitor/config.json}"
case "$CONFIG" in "~/"*) CONFIG="$HOME_DIR/${CONFIG#~/}";; esac
if [ -z "$HOST_ID" ] && [ -f "$CONFIG" ]; then
  HOST_ID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("host_id") or "")' "$CONFIG" 2>/dev/null || true)"
fi
if [ -z "$HOST_ID" ] && [ -z "$DRY" ] && [ -z "$PREFIX" ]; then
  echo "install-one-click.sh: --host-id CODE 必填（或 GITMONITOR_HOST_ID）；空 host_id 是旧版主发布模式，备机装完会与 primary 抢发布，拒绝装机" >&2
  exit 2
fi
HOST_ARGS=()
[ -n "$HOST_ID" ] && HOST_ARGS+=(--host-id "$HOST_ID")
[ -n "$PRIMARY_HOST" ] && HOST_ARGS+=(--primary-host "$PRIMARY_HOST")
INSTALL_START="$(date +%s)"
# 1) 部署单元（install.sh 幂等渲染，host_id 写入配置）
if [ -n "$PREFIX" ]; then
  bash "$ROOT/gitmonitor/deploy/install.sh" --prefix "$PREFIX" "${HOST_ARGS[@]}" $DRY
else
  bash "$ROOT/gitmonitor/deploy/install.sh" "${HOST_ARGS[@]}" $DRY
fi
# 2) 数据文件就位检查（仅打包布局；仓内布局产物在 data_dir，
# 由第 5 步验收读回 payload，不查仓根）
if [ "$LAYOUT" = packaged ]; then
  for f in team-quota-data.jsonl team-usage-history.jsonl intervention-series.json; do
    test -s "$ROOT/data/$f" && echo "data ok: $f" || { echo "data missing: $f" >&2; exit 1; }
  done
  test -s "$ROOT/payload.json" && echo "data ok: payload.json"
else
  echo "data: 仓内布局跳过打包数据检查，产物验收见第 5 步"
fi
# 3) 空间：源码就位 + 已装空间目录检测（建置走 artifact 工具，
# 脚本内做不了，缺失时明确给出唯一下一步，不静默成功）
test -d "$ROOT/gitmonitor/space" && echo "space source ok: gitmonitor/space"
SPACE_DIR="${GITMONITOR_SPACE_DIR:-$HOME_DIR/workspace/ts-spaces/git-jian-kong}"
case "$SPACE_DIR" in "~/"*) SPACE_DIR="$HOME_DIR/${SPACE_DIR#~/}";; esac
if [ -d "$SPACE_DIR" ]; then
  echo "space ok: $SPACE_DIR"
else
  echo "space missing: $SPACE_DIR -- 需用 artifact 工具从 gitmonitor/space/ 建置空间 git-jian-kong（脚本外唯一人工步之一）" >&2
fi
# 4) 守护钩子：注册稳定薄壳，逻辑随克隆更新。只拷盘上文件
# 不更新钩子运行时注册会被同步覆盖回旧版（2026-12-24 根因），
# 安装后必须用 hooks.update 把薄壳注册进运行时并 dry_run 读回。
HOOKS_DIR="$ROOT/hooks"
[ -f "$HOOKS_DIR/gitmonitor-guard-shim.sh" ] || HOOKS_DIR="$ROOT/gitmonitor/deploy/hooks"
if [ -z "$DRY" ] && [ -z "$PREFIX" ]; then
  mkdir -p "$HOME_DIR/hooks/scripts" "$HOME_DIR/hooks/definitions"
  cp "$HOOKS_DIR/gitmonitor-guard-shim.sh" "$HOME_DIR/hooks/scripts/gitmonitor-guard.sh"
  cp "$HOOKS_DIR/gitmonitor-guard.json" "$HOME_DIR/hooks/definitions/gitmonitor-guard.json"
  chmod +x "$HOME_DIR/hooks/scripts/gitmonitor-guard.sh"
  mkdir -p "$HOME_DIR/workspace/gitmonitor-host/data"
  echo "guard hook shim on disk: gitmonitor-guard (60s 自查)"
  echo "唯一人工步: 用 hooks 工具注册薄壳并 dry_run 读回（只拷文件不算装完），注册参数:"
  python3 - "$HOME_DIR/hooks/definitions/gitmonitor-guard.json" <<'PYEOF'
import json, sys
d = json.load(open(sys.argv[1]))
print(json.dumps({k: d.get(k) for k in
      ("id", "enabled", "script_path", "prompt",
       "poll_interval_secs", "script_timeout_secs", "delivery",
       "presentation_locale")}, ensure_ascii=False, indent=2))
PYEOF
else
  echo "guard hook: hooks/gitmonitor-guard-shim.sh + .json（dry-run/prefix 跳过注册）"
fi
# 5) 验收：等一轮真实 timer 触发的 payload 并读回判定
# （EXP-0009 手工跑通不算定时跑通）。--no-wait 跳过但明示未验收。
if [ -n "$DRY" ] || [ -n "$PREFIX" ]; then
  echo "acceptance: dry-run/prefix 跳过 timer 验收"
elif [ -n "$NO_WAIT" ]; then
  echo "acceptance: --no-wait 跳过，未验收（等下一轮 timer 后跑 python3 -m gitmonitor.deploy.install --accept $CONFIG 核读回）" >&2
else
  echo "acceptance: 等 timer 触发轮次 payload（最多 ${WAIT_SECS}s）..."
  (cd "$ROOT" && python3 -m gitmonitor.deploy.install --accept "$CONFIG" \
     --home "$HOME_DIR" --wait-secs "$WAIT_SECS" \
     --not-before-epoch "$INSTALL_START")
fi
echo "== 完成 =="
