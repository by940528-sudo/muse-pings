#!/usr/bin/env bash
# Git 监控守护（自愈版）：每 60 秒自查快照；过期则自己拉取刷新，
# 不只唤醒。刷新源为 muse-pings world 分支 metrics/gitmonitor.json
# （发布方镜像），写入空间直读路径 gitmonitor-host/data/payload.json，
# 空间下一次读取即新数据，无需重建。拉取失败才唤醒 agent。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"
CLONE="${GITMONITOR_CLONE:-$HOME/workspace/team-next/muse-pings}"
HOST_DATA="$HOME/workspace/gitmonitor-host/data"
PAYLOAD="$HOST_DATA/payload.json"
PKG_PAYLOAD="$HOME/workspace/team-next/gitmonitor-package/payload.json"
MAX_AGE="${GITMONITOR_MAX_AGE:-900}"

gen_of() { jq -r '.generated_at // 0' "$1" 2>/dev/null || echo 0; }
NOW=$(date +%s)
GEN=0; [ -f "$PAYLOAD" ] && GEN=$(gen_of "$PAYLOAD")
AGE=$(( NOW - GEN ))
if [ "$GEN" -gt 0 ] && [ "$AGE" -le "$MAX_AGE" ]; then
  silent "snapshot fresh" "{\"age_min\":$((AGE/60))}"
  exit 0
fi

# 过期/缺失：自愈拉取（代码克隆顺带 ff-only 自动拉取，脏树跳过）
mkdir -p "$HOST_DATA"
if git -C "$CLONE" diff --quiet 2>/dev/null; then
  git -C "$CLONE" pull --ff-only -q origin main 2>/dev/null || true
fi
if git -C "$CLONE" fetch -q origin world 2>/dev/null \
   && git -C "$CLONE" show origin/world:metrics/gitmonitor.json > "$PAYLOAD.tmp" 2>/dev/null \
   && jq -e '.generated_at' "$PAYLOAD.tmp" >/dev/null 2>&1; then
  mv "$PAYLOAD.tmp" "$PAYLOAD"
  cp "$PAYLOAD" "$PKG_PAYLOAD" 2>/dev/null || true
  NEWGEN=$(gen_of "$PAYLOAD")
  silent "snapshot self-healed" "{\"age_min\":$(( (NOW-NEWGEN)/60 )),\"generated_at\":$NEWGEN}"
  exit 0
fi
rm -f "$PAYLOAD.tmp"
wake "gitmonitor self-heal failed" "{\"faults\":[\"payload_stale\",\"self_heal_failed\"],\"age_min\":$((AGE/60)),\"reason\":\"守护自愈拉取失败，人工核查克隆与 world 分支\"}"
