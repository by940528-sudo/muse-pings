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
# fault 分类（不混报）：前端 space_frontend_stale（漂移）／
# space_frontend_fetch_failed（fetch 失败、按旧 ref 判的
# degraded）／space_frontend_check_failed（本地检查失败）；
# 数据 space_payload_missing（文件缺失）／
# space_payload_unparseable（坏 JSON 或缺 generated_at）／
# space_payload_stale（超 15 分钟）／space_payload_future
# （generated_at 在未来，时钟或生产者坏了）；守护自身
# guard_state_quarantined（state 坏文件已隔离保全）／
# guard_check_failed（守护脚本本身崩了）。
set -uo pipefail
source "$HATCH_HOOK_RUNTIME"

CLONE="${GITMONITOR_CLONE:-}"
if [ -z "$CLONE" ]; then
  for c in "$HOME/workspace/team-next/muse-pings" "$HOME/workspace/muse-pings"; do
    [ -e "$c/.git" ] && CLONE="$c" && break
  done
  CLONE="${CLONE:-$HOME/workspace/muse-pings}"
fi
SPACE_DIR="${GITMONITOR_SPACE_DIR:-$HOME/workspace/ts-spaces/git-jian-kong}"
STATE_DIR="${HATCH_HOOK_STATE_DIR:-$HOME/hooks/state}"
mkdir -p "$STATE_DIR"

RESULT=$(python3 - "$CLONE" "$SPACE_DIR" "$STATE_DIR" <<'PY'
import hashlib, json, os, sys, time
clone, space_dir, state_dir = sys.argv[1:4]
now = int(time.time())
state_path = os.path.join(state_dir, "gitmonitor-guard-new.json")
faults, detail = [], {}
# state 坏文件隔离保全：原字节存 .bad-<哈希> 再从空 state 起，
# 绝不静默当空表覆盖销毁（冷却记录与证据都在里面）。
state = {}
try:
    with open(state_path, "rb") as f:
        raw = f.read()
except OSError:
    raw = None
if raw is not None:
    try:
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("state is not an object")
        state = parsed
    except Exception:
        preserved = "%s.bad-%s" % (
            state_path, hashlib.sha256(raw).hexdigest()[:12])
        if not os.path.exists(preserved):
            with open(preserved, "wb") as f:
                f.write(raw)
        os.unlink(state_path)
        faults.append("guard_state_quarantined")
        detail["state_preserved"] = preserved
sys.path.insert(0, os.path.join(clone, "gitmonitor", "deploy"))
try:
    import space_frontend as sf
    fe = sf.check_frontend(
        clone, space_dir,
        os.path.join(state_dir, "guard-wake.json"), state, now)
except Exception as e:
    fe = {"status": "error", "error": str(e)[:300]}
detail["frontend"] = fe.get("status")
detail["degraded"] = bool(fe.get("degraded"))
if fe.get("status") == "stale":
    faults.append("space_frontend_stale")
    detail["changed_files"] = fe.get("changed_files", [])[:50]
    detail["missing_files"] = fe.get("missing_files", [])[:50]
    detail["extra_files"] = fe.get("extra_files", [])[:50]
    if fe.get("degraded"):
        faults.append("space_frontend_fetch_failed")
        detail["fetch_error"] = fe.get("fetch_error")
elif fe.get("status") == "degraded":
    faults.append("space_frontend_fetch_failed")
    detail["fetch_error"] = fe.get("fetch_error")
elif fe.get("status") == "error":
    faults.append(fe.get("fault") or "space_frontend_check_failed")
    detail["error"] = fe.get("error")
    if fe.get("fetch_error"):
        detail["fetch_error"] = fe.get("fetch_error")
# payload 分类：缺失/坏/陈旧/未来各报各的，不混成一个 stale。
age = None
payload_path = os.path.join(space_dir, "payload.json")
if not os.path.exists(payload_path):
    faults.append("space_payload_missing")
else:
    try:
        gen = json.load(open(payload_path))["generated_at"]
        if isinstance(gen, bool) or not isinstance(gen, (int, float)):
            raise ValueError("generated_at is not a number")
        age = now - int(gen)
    except Exception as e:
        faults.append("space_payload_unparseable")
        detail["payload_error"] = str(e)[:200]
    else:
        if age < -300:
            faults.append("space_payload_future")
        elif age > 900:
            faults.append("space_payload_stale")
detail["payload_age_sec"] = age
key = ",".join(faults) + ":" + str(detail.get("changed_files", "")) + ":" + str(detail.get("extra_files", ""))
last = state.get("guard") if isinstance(state.get("guard"), dict) else {}
try:
    last_wake_at = int(last.get("last_wake_at") or 0)
except (TypeError, ValueError):
    last_wake_at = 0
wake_now = bool(faults) and not (
    last.get("key") == key and now - last_wake_at < 2700)
if wake_now:
    state["guard"] = {"key": key, "last_wake_at": now}
tmp = state_path + ".tmp"
with open(tmp, "w") as f:
    json.dump(state, f)
os.replace(tmp, state_path)
print(json.dumps({"wake": wake_now, "faults": faults, "detail": detail}))
PY
) || RESULT='{"wake":true,"faults":["guard_check_failed"],"detail":{}}'

if [ "$(printf '%s' "$RESULT" | python3 -c 'import json,sys;print(json.load(sys.stdin)["wake"])')" = "True" ]; then
  wake "gitmonitor space sync needed" "$RESULT"
else
  silent "space current or wake suppressed" "$RESULT"
fi
