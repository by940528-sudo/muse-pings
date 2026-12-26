#!/usr/bin/env bash
# Git 监控空间守护（去中心化口径）：只做两件检测，不采集、不发布。
# 1. 前端漂移：space_frontend.check_frontend 双向比对 origin/main
#    的 gitmonitor/space/ 与已装空间（改/缺/多余旧文件都算漂移，
#    数据文件与生成件白名单除外），漂移 wake 宿主 agent 镜像重发。
# 2. 数据陈旧：空间根 payload.json generated_at 超 15 分钟 wake
#    宿主 agent 跑 publish.py panel 同步（hook 无连接器凭据，
#    不能自己聚合；宿主 next 轮顺手同步是常态，本守护是兜底）。
# 同一故障 45 分钟内只 wake 一次。旧中心采集/aux 逻辑已整类
# 删除，本脚本不恢复、不引用任何已删件。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"

CLONE="${GITMONITOR_CLONE:-}"
if [ -z "$CLONE" ]; then
  for c in "$HOME/workspace/team-next/muse-pings" "$HOME/workspace/muse-pings"; do
    [ -d "$c/.git" ] && CLONE="$c" && break
  done
  CLONE="${CLONE:-$HOME/workspace/muse-pings}"
fi
SPACE_DIR="${GITMONITOR_SPACE_DIR:-$HOME/workspace/ts-spaces/git-jian-kong}"
STATE_DIR="${HATCH_HOOK_STATE_DIR:-$HOME/hooks/state}"
mkdir -p "$STATE_DIR"

RESULT=$(python3 - "$CLONE" "$SPACE_DIR" "$STATE_DIR" <<'PY'
import json, os, sys, time
clone, space_dir, state_dir = sys.argv[1:4]
now = int(time.time())
state_path = os.path.join(state_dir, "gitmonitor-guard-new.json")
try:
    state = json.load(open(state_path))
except Exception:
    state = {}
sys.path.insert(0, os.path.join(clone, "gitmonitor", "deploy"))
try:
    import space_frontend as sf
    fe = sf.check_frontend(
        clone, space_dir,
        os.path.join(state_dir, "guard-wake.json"), state, now)
except Exception as e:
    fe = {"status": "error", "error": str(e)[:300]}
age = None
try:
    gen = json.load(open(os.path.join(space_dir, "payload.json")))["generated_at"]
    age = now - int(gen)
except Exception:
    pass
faults, detail = [], {"frontend": fe.get("status"), "payload_age_sec": age}
if fe.get("status") == "stale":
    faults.append("space_frontend_stale")
    detail["changed_files"] = fe.get("changed_files", [])[:50]
    detail["missing_files"] = fe.get("missing_files", [])[:50]
    detail["extra_files"] = fe.get("extra_files", [])[:50]
elif fe.get("status") == "error":
    faults.append("space_frontend_check_failed")
    detail["error"] = fe.get("error")
if age is None or age > 900:
    faults.append("space_payload_stale")
key = ",".join(faults) + ":" + str(detail.get("changed_files", "")) + ":" + str(detail.get("extra_files", ""))
last = state.get("guard") or {}
wake_now = bool(faults) and not (
    last.get("key") == key and now - int(last.get("last_wake_at") or 0) < 2700)
if wake_now:
    state["guard"] = {"key": key, "last_wake_at": now}
json.dump(state, open(state_path, "w"))
print(json.dumps({"wake": wake_now, "faults": faults, "detail": detail}))
PY
) || RESULT='{"wake":true,"faults":["guard_check_failed"],"detail":{}}'

if [ "$(printf '%s' "$RESULT" | python3 -c 'import json,sys;print(json.load(sys.stdin)["wake"])')" = "True" ]; then
  wake "gitmonitor space sync needed" "$RESULT"
else
  silent "space current or wake suppressed" "$RESULT"
fi
