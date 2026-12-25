#!/usr/bin/env bash
# Git 监控守护（自愈版，覆盖 VM 轮换坏法）：每 60 秒自查；
# 快照过期/缺失、克隆缺失/过旧、钩子定义丢失、数据目录丢失
# 都自己修，拉取失败才唤醒。刷新源为 muse-pings world 分支
# metrics/gitmonitor.json，写入空间直读路径
# gitmonitor-host/data/payload.json，空间下一次读取即新数据。
# GITMONITOR_GUARD_VERSION=7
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
HOST_DATA="$(expand_tilde "${GITMONITOR_HOST_DATA:-$HOME/workspace/gitmonitor-host/data}")"
PAYLOAD="$HOST_DATA/payload.json"
PKG_PAYLOAD="$(expand_tilde "${GITMONITOR_PKG_PAYLOAD:-$HOME/workspace/team-next/gitmonitor-package/payload.json}")"
# 空间沙箱读不到 host 目录，实际读空间根目录 payload.json（2026-12-24 最后一公里）
SPACE_PAYLOAD="$(expand_tilde "${GITMONITOR_SPACE_PAYLOAD:-$HOME/workspace/ts-spaces/git-jian-kong/payload.json}")"
DEF="$(expand_tilde "${GITMONITOR_DEF:-$HOME/hooks/definitions/gitmonitor-guard.json}")"
MAX_AGE="${GITMONITOR_MAX_AGE:-900}"
REPO_URL="${GITMONITOR_REPO_URL:-https://github.com/by940528-sudo/muse-pings.git}"

# 钩子定义丢失/被禁用（VM 轮换）：自己重写
if [ ! -f "$DEF" ] || ! grep -q '"enabled": true' "$DEF" 2>/dev/null; then
  mkdir -p "$(dirname "$DEF")"
  cat > "$DEF" <<'JSON'
{
  "version": 1,
  "id": "gitmonitor-guard",
  "enabled": true,
  "script_path": "~/hooks/scripts/gitmonitor-guard.sh",
  "prompt": "Git 监控守护唤醒：自愈失败，按 faults 核查克隆与 world 分支，修好后确认快照新鲜；无新 wake 不打扰用户。守护注册脚本必须是薄壳 gitmonitor-guard-shim.sh（逻辑走克隆），若运行时注册的不是薄壳，用 hooks.update 注册薄壳并 dry_run 读回，只拷盘上文件不算装完。",
  "poll_interval_secs": 60,
  "script_timeout_secs": 600,
  "delivery": { "surface": "main" },
  "presentation_locale": "zh-CN"
}
JSON
fi
chmod +x "$0" 2>/dev/null || true
STATE="$(expand_tilde "${GITMONITOR_STATE:-$HOME/hooks/state/gitmonitor-guard.json}")"
mkdir -p "$(dirname "$STATE")"
exec 9>"$STATE.lock"
if ! flock -n 9; then silent "guard_locked" "{}"; exit 0; fi
mkdir -p "$HOST_DATA" "$(dirname "$PKG_PAYLOAD")" "$(dirname "$SPACE_PAYLOAD")"

# 消费 guard-wake.json（wake-file 协议，deploy/README）：guard timer
# 与 space-sync 前端检查（9726）把唤醒写进数据目录，钩子是唯一把
# 它变成 agent 唤醒的消费者；不消费则唤醒永远躺在文件里（EXP-0004
# 留痕须有消费者）。已投递 wake_id 去重（协议要求），消费走
# guard.py --consume-wake 的原子改名，不手删文件。
WAKE_FILE="$HOST_DATA/guard-wake.json"
if [ -f "$WAKE_FILE" ] && [ -f "$CLONE/gitmonitor/guard.py" ]; then
  CONSUMED=$(python3 "$CLONE/gitmonitor/guard.py" --consume-wake --wake-file "$WAKE_FILE" 2>/dev/null)
  if [ "$?" = 3 ] && [ -n "$CONSUMED" ]; then
    FRESH=$(printf '%s' "$CONSUMED" | python3 -c '
import json, sys
delivered_path = sys.argv[1]
try:
    delivered = set(open(delivered_path).read().split())
except OSError:
    delivered = set()
wakes = [w for w in json.load(sys.stdin).get("wakes", [])
         if w.get("wake_id") not in delivered]
if wakes:
    with open(delivered_path, "a") as f:
        for w in wakes:
            f.write(str(w.get("wake_id")) + "\n")
    print(json.dumps({"faults": sorted({x for w in wakes for x in w.get("faults") or []}),
                      "wakes": wakes}, ensure_ascii=False))
' "$STATE.delivered" 2>/dev/null)
    if [ -n "$FRESH" ]; then
      wake "gitmonitor guard wake" "$FRESH"
      exit 0
    fi
  fi
fi

SPACE_DIR="$(dirname "$SPACE_PAYLOAD")"
aux_ok() { # 四页文件齐全且新鲜才算好：空间 payload 有效、人工介入
  # generated_at 不落后 host 超 MAX_AGE、用量 sync_ts 在 MAX_AGE 内
  valid_payload "$SPACE_PAYLOAD" || return 1
  local igen qsync
  igen=$(gen_of "$SPACE_DIR/intervention-series.json")
  case "$igen" in ''|*[!0-9]*) return 1;; esac
  [ $(( NOW - igen )) -le $(( MAX_AGE + 120 )) ] || return 1
  qsync=$(jq -s -r 'map(.sync_ts // 0) | max // 0' "$SPACE_DIR/team-quota-data.jsonl" 2>/dev/null || echo 0)
  case "$qsync" in ''|*[!0-9]*) return 1;; esac
  [ "$qsync" -gt 0 ] && [ $(( NOW - qsync )) -le $(( MAX_AGE + 120 )) ]
}
run_aux() { # 用量/人工介入随守护刷新；封装包 aux 优先、克隆兜底：
  # 克隆会被 team 自动更新重置回 main 旧版，旧 aux 久未更新计数
  # 不排除组织仓且 aux_ok 只验新鲜，先跑克隆会让封装包新逻辑
  # 永远轮不到（2026-12-24 stalePool 7 含组织仓 #119/#120）。
  # 先跑同目录 stale_series 刷新当小时条目，再跑 aux 组装。
  local dir
  for dir in "$HOME/workspace/team-next/gitmonitor-package/gitmonitor/deploy" \
             "$CLONE/gitmonitor/deploy"; do
    [ -f "$dir/space_aux_build.py" ] || continue
    [ -f "$dir/stale_series.py" ] && python3 "$dir/stale_series.py" >/dev/null 2>&1 || true
    python3 "$dir/space_aux_build.py" >/dev/null 2>&1 || true
    aux_ok && return 0
  done
  aux_ok
}
gen_of() { jq -r '.generated_at // 0' "$1" 2>/dev/null || echo 0; }
# 残桩（只有 generated_at、无 snapshot/pools）不算数据：单据/余量页会空，
# 新鲜度判据必须验内容完整，不能只看时间戳（2026-12-24 残桩事故）
valid_payload() { jq -e '(.generated_at|type=="number") and (.snapshot|type=="object") and (.pools|type=="object" or type=="array")' "$1" >/dev/null 2>&1; }
NOW=$(date +%s)
GEN=0; [ -f "$PAYLOAD" ] && valid_payload "$PAYLOAD" && GEN=$(gen_of "$PAYLOAD")
case "$GEN" in ''|*[!0-9]*) GEN=0;; esac
AGE=$(( NOW - GEN ))
if [ "$GEN" -gt 0 ]; then AGE_MIN=$((AGE/60)); LOCAL_FAULT=payload_stale
else AGE_MIN=null; LOCAL_FAULT=payload_missing; fi
if [ "$GEN" -gt 0 ] && [ "$AGE" -le "$MAX_AGE" ]; then
  # host 新鲜也核封装包：缺失/过期/与 host 不一致就补同步
  for DST in "$PKG_PAYLOAD" "$SPACE_PAYLOAD"; do
    DST_GEN=0; [ -f "$DST" ] && DST_GEN=$(gen_of "$DST")
    if [ "$DST_GEN" != "$GEN" ] || ! valid_payload "$DST"; then cp "$PAYLOAD" "$DST" 2>/dev/null || true; fi
  done
  AUX=false; run_aux && AUX=true
  silent "snapshot fresh" "{\"age_min\":$AGE_MIN,\"aux_ok\":$AUX}"
  exit 0
fi

# 克隆缺失（VM 轮换）：重新克隆；过旧且干净：ff-only 拉取
if [ ! -d "$CLONE/.git" ]; then
  mkdir -p "$(dirname "$CLONE")"
  git clone -q --depth 1 "$REPO_URL" "$CLONE" 2>/dev/null || true
elif git -C "$CLONE" diff --quiet 2>/dev/null; then
  git -C "$CLONE" pull --ff-only -q origin main 2>/dev/null || true
fi
FAIL_FAULT=self_heal_failed; SRC_AGE_MIN=null
if git -C "$CLONE" fetch -q origin world:refs/remotes/origin/world 2>/dev/null \
   && git -C "$CLONE" show origin/world:metrics/gitmonitor.json > "$PAYLOAD.tmp" 2>/dev/null \
   && valid_payload "$PAYLOAD.tmp"; then
  SRCGEN=$(gen_of "$PAYLOAD.tmp")
  case "$SRCGEN" in ''|*[!0-9]*) SRCGEN=0;; esac
  # 源快照本身过期（采集/发布冻结）不得覆盖、不得报自愈成功：
  # 走失败唤醒路径，faults 区分 source_stale（留 120 秒时钟偏差）
  if [ "$SRCGEN" -gt 0 ] && [ $(( NOW - SRCGEN )) -le $(( MAX_AGE + 120 )) ]; then
    mv "$PAYLOAD.tmp" "$PAYLOAD"
    cp "$PAYLOAD" "$PKG_PAYLOAD" 2>/dev/null || true
    cp "$PAYLOAD" "$SPACE_PAYLOAD" 2>/dev/null || true
    rm -f "$STATE"
    AUX=false; run_aux && AUX=true
    silent "snapshot self-healed" "{\"age_min\":$(( (NOW-SRCGEN)/60 )),\"generated_at\":$SRCGEN,\"aux_ok\":$AUX}"
    exit 0
  fi
  FAIL_FAULT=source_stale
  [ "$SRCGEN" -gt 0 ] && SRC_AGE_MIN=$(( (NOW-SRCGEN)/60 ))
fi
rm -f "$PAYLOAD.tmp"
# 失败唤醒带 6 小时冷却（仿 v3-service-guard），成功清状态
LAST=$(jq -r '.last_wake // 0' "$STATE" 2>/dev/null || echo 0)
if [ $(( NOW - LAST )) -lt 21600 ]; then
  silent "self_heal_failed_cooldown" "{\"faults\":[\"$LOCAL_FAULT\",\"$FAIL_FAULT\"],\"age_min\":$AGE_MIN,\"source_age_min\":$SRC_AGE_MIN}"; exit 0
fi
printf '{"last_wake":%s}\n' "$NOW" > "$STATE"
wake "gitmonitor self-heal failed" "{\"faults\":[\"$LOCAL_FAULT\",\"$FAIL_FAULT\"],\"age_min\":$AGE_MIN,\"source_age_min\":$SRC_AGE_MIN,\"reason\":\"守护自愈失败（源过期或拉取失败），人工核查采集发布与 world 分支\"}"
