#!/usr/bin/env python3
"""doorbell — 门铃脚本（by940528-sudo/muse-ops#307，设计 §4.1/§3.4/
§9 Phase 4 任务 1；bai0 自动档位 by940528-sudo/muse-ops#361）。

B 形态（4A 演练结论：A 形态事件直达不成立）：定时唤醒保留，本脚本
是唤醒时 LLM 之前的无 LLM 脚本段，四件事：
1. 启动即写心跳：存活 epoch＋能力位（board_read/shell/
   brief_ver_verified/quota）＋额度三数（脚本自取：used_pct/reset_at
   直读 subscription-status、quota_rem 取写戳预读响应头
   remaining，取不到写 unknown 不沿用旧戳），落 stamps 分支本人戳文件（与 team next
   同一落点同一格式，解析正本 teamlib.parse_stamp）。
2. fetch world 分支，读 inbox/<代号>.json 与 inbox/pool.json，
   收件箱摘要比对：digest 与上一轮本地状态比对，给出新增/消解
   义务 id（比对只报变化，不承载义务本身）。
3. 空轮判定：本人义务与可认领池义务皆空才判空轮；数据源
   degraded 且无可用收件箱时判 unknown，绝不冒充空轮。
4. world 过期响亮报红：world 快照过期（>15 分钟）/缺失/坏档时
   不本地现算兜底、不产出义务清单冒充新鲜，空轮判 unknown 并
   出 WORLD_STALE=1 机读行（终稿第 6 条；代价明知：Actions
   故障时成员取不到义务，报红与告警链路为唯一对冲）。
5. 陈旧触发腿（by940528-sudo/muse-ops#498）：world.json 年龄
   >300 秒（或缺失/坏档）时发 1 次 repository_dispatch
   （event_type=cross-repo-event、载荷 event=stale-refresh、不带
   正文）触发 muse-pings 本仓 world 事件腿增量重读，跨仓
   新鲜度目标 ≤10 分钟。不依赖私有仓 Actions 分钟（耗尽至
   2027-01-01）与 GitHub schedule 投递（实测中位约 76 分钟），
   不新增定时任务——搭每机唯一唤醒源 team-next 的门铃段，全队
   任一成员门铃都可触发。防环三重：载荷无正文无级联；本地状态
   记上次触发的 generated_at、同值 300 秒内不重发；生成侧
   worldbuild 新鲜守卫（年龄 <240 秒跳过）使多成员同窗触发只
   真正跑一轮。dispatch 经 gh.transport 收口计数，分桶
   POST dispatches@muse-pings 随下轮心跳 gm_segments 入账。

唤醒间隔：其余成员恒定 15 分钟，不随用量切换；bai0 按用量
档位切换 45 分钟↔2 小时（u>t 切慢档，线性不用 √t）；门铃每轮
机算 interval_min 进摘要，简报指示本人改 schedule。
池义务不呈现为可认领（claim 硬拦在 team claim 同口径）、
额度不对 bai0 出停接文案（teamlib.quota_route_text）；
`--install-plan` 按身份给出统一安装选件（bai0 不装通用 SOUL）。

附录 C 最低要求：幂等（同轮重跑心跳覆盖本人戳、摘要比对以
digest 为准）、单实例锁（flock 非阻塞，第二实例直接报 locked
退出）、启动即写心跳（先于 fetch/现算）、失败留日志（state 目录
doorbell-<代号>.log，JSON 行）。

用法：
  python3 doorbell.py --as bai6 [--root <muse-pings 克隆>]
      [--state-dir <目录>] [--dry-run] [--no-heartbeat]
      [--brief-ver-verified <版号>] [--board-read full|text-only]
      [--shell ok|blocked] [--install-plan]
输出：人读一行＋机读行 EMPTY_ROUND/INBOX_DIGEST
＋ DOORBELL_JSON 一行（全量摘要）。
"""
import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import execsnap  # noqa: E402 执行件快照（ops#524）
import flags  # noqa: E402 开关统一登记入口（ops#645）
if __name__ == "__main__":
    # 启动快照（ops#524 候选 A）：import 同目录模块前快照
    # 执行闭包 re-exec，并发 reset 换文件不混载在跑门铃
    _snap_rc = execsnap.reexec(__file__, sys.argv[1:])
    if _snap_rc is not None:
        raise SystemExit(_snap_rc)
import inbox  # noqa: E402 收件箱判读面（判据层）
import orgfacts  # noqa: E402 组织仓 ref 状态成员机发布面
import boardactivity  # noqa: E402 capability slug 判读单点
import teamlib  # noqa: E402 档位/额度/戳解析唯一正本

DOORBELL_VER = "doorbell-8"  # doorbell-8＝by940528-sudo/muse-ops#614 板行 4351 命令层瘦身（收件箱判读面下沉 inbox 判据层、claimable_pool 归位 teamlib，门铃只解析与调度；沿革在 git 历史）
REPO = "by940528-sudo/muse-pings"
STAMPS_BRANCH = "stamps"
WORLD_REFRESH_STALE_SEC = 300   # ops#498：年龄 >300 秒触发重读
WORLD_REFRESH_RETRY_SEC = 300   # 同 generated_at 触发后抑制窗
SUBSCRIPTION_STATUS_BIN = "/opt/hatch/bin/subscription-status"
_MEMBER = re.compile(r"^bai\d+$")


# ---------------------------------------------------------------- 纯判读

def install_plan(member):
    """统一安装按身份选件：同一工具包，其余成员间隔恒定 15 分钟、
    bai0 按用量档位切换 45↔120（u>t 切慢档），安装先设快档、每轮
    门铃机算改 schedule；bai0 不装通用 SOUL、不认领池任务。"""
    bai0 = member in teamlib.AUTO_ASSIGN_EXCLUDED
    return {
        "member": member,
        "interval_min": teamlib.wake_interval_min(member),
        "interval_rule": ("45 分钟↔2 小时切换（bai0，u>t 切慢档）"
                          if bai0 else
                          "恒定 15 分钟（不随用量切换）"),
        "interval_hardcoded_in_body": False,
        "soul_template": ("不装通用 SOUL（bai0 本人版）" if bai0
                          else "通用 SOUL（非 bai0 成员版）"),
        "pool_claim": ("不认领池任务（呈现排除＋claim 硬拦），"
                       "只走点名行" if bai0 else "池内认领"),
        "heartbeat_ttl_sec": teamlib.heartbeat_stale_sec(member),
    }


def inbox_digest(mine, pool_claimable):
    """收件箱摘要：义务 id＋kind＋目标的确定性哈希（顺序无关）。"""
    items = sorted(
        f"{o.get('id')}:{o.get('kind')}:"
        f"{(o.get('target') or {}).get('type')}:"
        f"{(o.get('target') or {}).get('ref')}"
        for o in list(mine or []) + list(pool_claimable or []))
    return hashlib.sha256("\n".join(items).encode()).hexdigest()[:16]


def compare_inbox(prev_ids, mine, pool_claimable):
    """与上一轮义务 id 集比对 -> (digest, 新增 id, 消解 id)。"""
    ids = {o.get("id") for o in list(mine or [])
           + list(pool_claimable or []) if o.get("id")}
    prev = set(prev_ids or [])
    return (inbox_digest(mine, pool_claimable),
            sorted(ids - prev), sorted(prev - ids))


def judge_empty(mine, pool_claimable, degraded, snapshot_ok=True):
    """空轮判定：本人＋可认领池皆空且数据源可用才 True；
    degraded 且无任何义务数据时 None（unknown，不冒充空轮）；
    有义务恒 False（degraded 只另行标注）。机器动作义务
    （close/stale-lease，登记表 machine 且无收件箱路径）不算
    成员义务：仅有 close 时空轮为真（ops#519 验收判据）。"""
    mine = [o for o in mine or []
            if not ((teamlib.obligation_route(o) or {}).get("machine")
                    and not teamlib.obligation_in_inbox(o))]
    if mine or pool_claimable:
        return False
    if degraded or not snapshot_ok:
        # 快照过期/与上一轮不一致（ops#589 §3-A）：只报未知，
        # 不报空轮——旧快照的空不证明现状空。
        return None
    return True


def _epoch_or_none(value):
    """epoch 归一：有限数值（bool 除外）原样返回，其余一律 None
    （缺失/坏档）。world.json 与本地状态都是外部档，字段类型坏
    （字符串/对象/NaN 等）不得让门铃整轮崩，归一后按缺失处理。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        return None
    return value


def world_refresh_decision(generated, now, last=None):
    """陈旧触发判读（ops#498，纯函数）：返回 (是否触发, 理由)。
    generated 为 world.json generated_at（None/非数值＝缺失/坏档）；
    last 为本地状态上次成功触发 {generated_at, at}（非 dict 或
    at 非数值按无抑制处理）。新鲜不触发；同一 generated_at 已在
    抑制窗内触发过不重发（防环/防重复）；其余触发——含缺失/坏档
    （生成侧重读即自愈）。"""
    generated = _epoch_or_none(generated)
    if generated is not None and now - generated <= WORLD_REFRESH_STALE_SEC:
        return False, f"world 新鲜（age={now - generated}s）"
    last_at = _epoch_or_none(last.get("at")) if isinstance(last, dict) \
        else None
    if isinstance(last, dict) \
            and _epoch_or_none(last.get("generated_at")) == generated \
            and last_at is not None \
            and now - last_at < WORLD_REFRESH_RETRY_SEC:
        return False, "同一 generated_at 已触发、抑制窗内不重发"
    age = "缺失/坏档" if generated is None else f"age={now - generated}s"
    return True, f"world 陈旧（{age}），触发 stale-refresh"


def trigger_world_refresh(member, generated, now, transport=None):
    """发 repository_dispatch 触发 world（ops#498）。
    载荷只带事件型/请求者/所见 generated_at/发送时刻，不带正文
    （无级联面）；经 gh.transport 收口，REST 分桶入账。
    返回 (是否成功, HTTP 状态)。"""
    if transport is None:
        from gh import transport  # noqa: F811 写传输正本
    status, _data = transport.call_api(
        "POST", REPO, "dispatches",
        {"event_type": "cross-repo-event",
         "client_payload": {"event": "stale-refresh",
                            "requester": member,
                            "world_generated_at": generated,
                            "sent_at": now}})
    return status in (200, 201, 204), status


def _team_ver(root):
    """本机克隆 team 脚本版号（TEAM_VER 定义行唯一正本在 team 文件，
    门铃只读不另立一份）；读不到返回 None，心跳沿用上一戳。"""
    try:
        with open(os.path.join(root, "team"), encoding="utf-8") as f:
            m = re.search(r'^TEAM_VER\s*=\s*"(v\d+)"', f.read(), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def template_state(state_dir, member, now, fresh_sec=2 * 3600):
    """薄壳装载状态（thin_shell.py 每轮写 <代号>-template.json）：
    本轮装载的正文
    版本与来源，供心跳落 template_ver/template_src 版本戳，
    巡查/文员读戳核版本。无状态文件（未切换薄壳）或状态过期
    （>2 小时，非本轮装载）返回 none/none，不冒充已装载。"""
    try:
        with open(os.path.join(state_dir, f"{member}-template.json"),
                  encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {"template_ver": "none", "template_src": "none"}
    loaded = st.get("loaded_at")
    if st.get("member") != member or not isinstance(loaded, int) \
            or not (-300 <= now - loaded <= fresh_sec):
        return {"template_ver": "none", "template_src": "none"}
    return {"template_ver": st.get("template_ver") or "none",
            "template_src": st.get("template_src") or "none"}


def heartbeat_content(now, report, capability,
                      prev_stamp=None, team_ver=None, rest_lines=(),
                      template=None):
    """心跳戳文本（唯一写戳路径，by940528-sudo/muse-ops#310 板行
    2705）：首行 epoch、三数、team_ver（本机克隆现行版，读不到沿用
    上一戳）、brief_ver/brief_ver_verified 沿用上一戳（学习差集打印
    与 brief_gap 已退役，版号只作能力位留痕、不再逐轮更新）、
    round_gap（与上一戳间隔秒）、能力位、doorbell_ver（间隔机算：
    其余恒定 15 分钟、bai0 按戳内额度三数判档，戳行不带间隔字段），
    schema_ver（戳格式版本，兼容逼删水位判读见 flags）、
    尾随 REST 打点三行（rest_lines 由写路 peek 捎带）。"""
    prev_raw = (prev_stamp or {}).get("raw") or {}
    prev_epoch = (prev_stamp or {}).get("epoch")
    cap = dict(capability or {})
    if not cap.get("brief_ver_verified") or \
            cap.get("brief_ver_verified") == "none":
        cap["brief_ver_verified"] = \
            prev_raw.get("brief_ver_verified") or "none"
    # capability_slugs 持有者自报（出处见 rules.registry）：
    # 本轮未显式给值时沿用上一戳，不因门铃轮次丢失持有声明；
    # 显式给空串为清除（cap 含键且为空串时不沿用）。
    if cap.get("capability_slugs") is None:
        cap["capability_slugs"] = \
            prev_raw.get("capability_slugs") or ""
    cap["capability_slugs"] = ",".join(
        boardactivity.parse_capability_slugs(
            cap.get("capability_slugs")))
    lines = [str(int(now)),
             f"used_pct: {report.get('used_pct') or 'unknown'}",
             f"quota_rem: {report.get('quota_rem') or 'unknown'}",
             f"reset_at: {report.get('reset_at') or 'unknown'}",
             f"team_ver: {team_ver or prev_raw.get('team_ver') or 'none'}",
             f"brief_ver: {prev_raw.get('brief_ver') or 'none'}",
             "round_gap: " + (str(int(now) - int(prev_epoch))
                              if prev_epoch else "none")]
    lines += teamlib.capability_lines(cap)
    tpl = template or {}
    lines.append(f"template_ver: {tpl.get('template_ver') or 'none'}")
    lines.append(f"template_src: {tpl.get('template_src') or 'none'}")
    lines.append(f"doorbell_ver: {DOORBELL_VER}")
    lines.append(f"schema_ver: {flags.STAMP_SCHEMA_VER}")
    lines += list(rest_lines or ())
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- IO 适配

def _git(root, args, timeout=120):
    return subprocess.run(["git", "-C", root] + list(args),
                          capture_output=True, text=True,
                          timeout=timeout,
                          env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def fetch_branches(root, branches):
    """fetch 指定分支（显式 refspec，teamlib.fetch_args 唯一实现）；
    失败逐条记 degraded，不拖垮整轮（本地旧快照仍可判读并标注）。"""
    degraded = []
    for branch in branches:
        try:
            r = _git(root, teamlib.fetch_args(branch))
            if r.returncode != 0:
                degraded.append(
                    f"fetch {branch} 失败：{r.stderr.strip()[:200]}")
        except Exception as e:  # 超时/无 git 等
            degraded.append(f"fetch {branch} 异常：{e}")
    return degraded


def quota_report(now, transport=None):
    """额度三数脚本自取：used_pct/reset_at 直读 subscription-status，
    quota_rem 取本进程最近响应头 remaining（写戳预读后由
    _heartbeat_pre_read 补填）；取不到写 unknown，绝不沿用旧戳。"""
    pct = reset = rem = None
    try:
        r = subprocess.run(
            [SUBSCRIPTION_STATUS_BIN, "status"], capture_output=True,
            text=True, timeout=10,
            env={**os.environ, "JARVIS_USER_TIMEZONE": "Asia/Tokyo",
                 "TZ": "Asia/Tokyo"})
        if r.returncode == 0:
            pct, reset = teamlib.parse_subscription_status(r.stdout, now)
    except Exception:
        pass
    # 成员机零 REST 读：quota_rem 不查 /rate_limit，只用响应头
    # remaining。本函数在门铃进程首个 REST 之前调用，此时恒无
    # 响应头，unknown 是预期中间态，写戳预读后补填（见
    # _heartbeat_pre_read）；单独调用本函数不得据此判报额断裂。
    if transport is None:
        from gh import transport  # noqa: F811 写传输正本
    try:
        got = transport.last_response_remaining()
        if got is not None:
            rem = str(int(got))
    except Exception:
        pass
    return {"used_pct": pct or "unknown",
            "quota_rem": rem or "unknown",
            "reset_at": reset or "unknown"}


def _heartbeat_pre_read(member, report, backend):
    """写戳前预读现行戳 sha：写路本就要做的那次 GET 提前到组戳
    之前，其响应头 remaining 填 quota_rem，sha 交 write_file 的
    known_sha 免重复 GET，零额外 REST。预读失败返回 None，写路
    照旧自读重试，quota_rem 保持 unknown 不冒充新鲜。"""
    import store
    be = backend or store.RestBackend()
    sha = None
    try:
        _st, _text, sha = be.get_contents(
            REPO, f"stamps/{member}.txt", branch=STAMPS_BRANCH)
    except Exception:
        sha = None
    if report.get("quota_rem") in (None, "unknown"):
        try:
            got = None
            fn = getattr(backend, "last_response_remaining", None) \
                if backend is not None else None
            if fn is not None:
                got = fn()
            if got is None:
                from gh import transport
                got = transport.last_response_remaining()
            if got is not None:
                report["quota_rem"] = str(int(got))
        except Exception:
            pass
    return sha


def write_heartbeat(member, content, backend=None, known_sha=None):
    """写本人戳到 stamps 分支（经 store 单点 write_file：读现行
    sha 带 CAS 写，本人文件只有本人写、幂等覆盖）。失败当轮
    重试一次——含 CAS 冲突与非冲突失败（by940528-sudo/muse-ops#595
    方案 §3-G②：心跳写入失败不静默等下一轮）；两次都失败返回
    False，调用方响亮报错。返回 (ok, 说明，说明含 attempts 次数)。"""
    import store
    path = f"stamps/{member}.txt"
    attempts = [1]
    try:
        store.Store(backend or store.RestBackend(), repo=REPO).write_file(
            path, content, f"doorbell heartbeat by {member}",
            branch=STAMPS_BRANCH, known_sha=known_sha, retries=2,
            on_retry=lambda *a: attempts.__setitem__(0, 2))
    except store.WriteError as e:
        return False, (f"heartbeat 写失败（attempts=2，当轮重试后仍失败，"
                       f"{e.detail}）")
    return True, (f"heartbeat 已写 stamps/{member}.txt"
                  f"（attempts={attempts[0]}）")


# ---------------------------------------------------------------- 状态/日志

def _state_path(state_dir, member):
    return os.path.join(state_dir, f"doorbell-{member}.json")


def load_state(state_dir, member):
    try:
        with open(_state_path(state_dir, member), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state_dir, member, state):
    os.makedirs(state_dir, exist_ok=True)
    path = _state_path(state_dir, member)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)          # 原子写，杀进程不留半档


def append_log(state_dir, member, entry):
    """失败/degraded 留日志（JSON 行）；超 256KB 截尾保留近段。"""
    try:
        os.makedirs(state_dir, exist_ok=True)
        path = os.path.join(state_dir, f"doorbell-{member}.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if os.path.getsize(path) > 256 * 1024:
            with open(path, encoding="utf-8") as f:
                tail = f.readlines()[-200:]
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(tail)
    except OSError:
        pass


class SingleInstance:
    """单实例锁：flock 非阻塞，进程退出自动释放（杀进程不留死锁）。"""

    def __init__(self, state_dir, member):
        self.path = os.path.join(state_dir, f"doorbell-{member}.lock")
        self.fh = None

    def acquire(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.fh = open(self.path, "a+")  # noqa: SIM115 锁句柄须保活
        try:
            fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.fh.close()
            self.fh = None
            return False

    def release(self):
        if self.fh:
            self.fh.close()
            self.fh = None


# ---------------------------------------------------------------- 主流程

def _org_facts_leg(member, root, now, dry_run, degraded):
    """组织仓 ref 状态成员机发布腿（裁定 A 发布面）：持组织凭据的成员机每轮门铃顺带把板面组织
    ref 状态发布 world org-facts.json 供 Actions patrol
    消费（文员凭据读不到组织仓、不给 Actions 新增组织
    令牌）。best-effort：失败记 degraded 出声、不改空轮
    判读、不拖垮心跳；发布面节流在 orgfacts.publish 内，
    多成员同窗只一台真读。板面行取刚 fetch 的 world.json
    board 段；world 缺失/坏档跳过（不拿空板面清发布面）。"""
    if dry_run:
        return {"published": False, "reason": "dry-run 跳过"}
    try:
        text = inbox.read_branch_file(
            root, inbox.WORLD_BRANCH, "world.json")
        doc = json.loads(text) if text else None
        rows = (doc or {}).get("board")
        if not isinstance(rows, list):
            return {"published": False,
                    "reason": "world.json 板面不可读，跳过"}
        out = orgfacts.publish(root, member, rows, now=now)
        if not out.get("published") and out.get("errors"):
            # 全失败不写面（orgfacts 口径）：出声 degraded，
            # 不让无/失效凭据成员静默占节流窗。
            degraded.append(
                f"组织仓状态发布未写面：{out.get('reason')}")
        return out
    except Exception as e:  # 发布失败出声，下轮/他机补发布
        degraded.append(f"组织仓状态发布失败：{e}")
        return {"published": False, "reason": f"发布失败：{e}"}


def run(member, root=".", state_dir=None, dry_run=False,
        no_heartbeat=False, capability=None, now=None,
        transport=None, report_fn=None,
        fetch_fn=None, fresh_sec=teamlib.WORLD_FRESH_SEC):
    """一轮门铃：锁 -> 心跳 -> fetch world -> 收件箱比对/空轮判定。
    IO 件皆可注入（夹具用）；返回摘要 dict。"""
    now = int(now if now is not None else time.time())
    state_dir = state_dir or os.path.expanduser(
        "~/.local/state/team-doorbell")
    lock = SingleInstance(state_dir, member)
    if not lock.acquire():
        return {"member": member, "locked": True, "at": now,
                "empty_round": None, "degraded": ["已有门铃实例在跑"]}
    try:
        return _run_locked(member, root, state_dir, dry_run,
                           no_heartbeat, capability or {}, now,
                           transport, report_fn, fetch_fn,
                           fresh_sec)
    finally:
        lock.release()


def _run_locked(member, root, state_dir, dry_run, no_heartbeat,
                capability, now, transport, report_fn,
                fetch_fn, fresh_sec):
    degraded = []
    # 1) 启动即写心跳（先于 fetch/现算；dry-run/--no-heartbeat 跳过写）
    report = (report_fn or quota_report)(now, transport=transport)
    cap = {
        "board_read": capability.get("board_read") or (
            "full" if os.path.isdir(os.path.join(root, "board"))
            else "text-only"),
        "shell": capability.get("shell") or "ok",
        "brief_ver_verified": capability.get("brief_ver_verified")
        or "none",
        "quota": "ok" if report.get("used_pct") not in (None, "unknown")
        else "unknown",
        "capability_slugs": capability.get("capability_slugs")}
    heartbeat = {"written": False, "note": "dry-run/--no-heartbeat 跳过"}
    if not dry_run and not no_heartbeat:
        prev_text = inbox.read_branch_file(root, STAMPS_BRANCH, f"stamps/{member}.txt")
        prev_stamp = teamlib.parse_stamp(prev_text) if prev_text else None
        # REST 打点增量随心跳捎带（原 team next 写戳捎带，板行 2705
        # 随唯一写戳路径迁移）：peek 不销账，写成后才 commit。
        rest_snap, rest_lines = None, []
        try:
            from gh import transport as _transport
            _segs, _cum, rest_snap = _transport.peek_gm_delta()
            rest_lines = teamlib.gm_stamp_lines(_segs, gm_cum=_cum)
        except Exception:
            rest_snap = None
        known_sha = _heartbeat_pre_read(member, report, transport)
        content = heartbeat_content(now, report, cap, prev_stamp,
                                    team_ver=_team_ver(root), rest_lines=rest_lines,
                                    template=template_state(state_dir, member, now))
        ok, note = write_heartbeat(member, content, backend=transport,
                                   known_sha=known_sha)
        heartbeat = {"written": ok, "note": note}
        if ok and rest_snap is not None:
            try:
                from gh import transport as _transport
                _transport.commit_gm_delta(rest_snap)
            except Exception:
                pass
        if not ok:
            degraded.append(note)
            print(f"HEARTBEAT_FAIL {member}：{note}（存活戳未更新，"
                  "本轮响亮报错不静默）", file=sys.stderr)
    # 2) fetch world＋stamps，失败记 degraded 继续
    degraded += (fetch_fn or fetch_branches)(
        root, [inbox.WORLD_BRANCH, STAMPS_BRANCH])
    org_facts = _org_facts_leg(member, root, now, dry_run, degraded)
    # 3) 收件箱：新鲜用 world，过期/缺失/坏档响亮报红（不现算）
    _inbox = inbox.world_inbox_full(
        root, member, now, fresh_sec=fresh_sec)
    mine, pool, source = _inbox["mine"], _inbox["pool"], _inbox["source"]
    deg, generated = _inbox["degraded"], _inbox["generated_at"]
    freshness = _inbox["freshness"]
    snapshot = _inbox["snapshot_id"]
    # degraded 一律影响空轮判定：world 过期/缺失时义务清单为空
    # 产出，判 unknown 不冒充空轮（终稿第 6 条报红口径）。
    source_degraded = list(deg)
    degraded += deg
    world_stale = source in ("world-stale", "degraded")
    pool_ok = teamlib.claimable_pool(pool, member, now)
    prev = load_state(state_dir, member)
    # 同快照判定（ops#589）：本轮快照过期，或截至时刻较上一轮
    # 倒退（不一致），空轮只报未知不报空轮。
    prev_as_of = _epoch_or_none(prev.get("snapshot_as_of"))
    # 倒退只在同来源间比（现算时刻恒新于 world generated_at，
    # 来源切换不算倒退；同来源时刻变旧才是快照不一致）。
    snapshot_ok = not freshness["stale"] and not (
        prev.get("snapshot_source") == source
        and prev_as_of is not None and freshness["as_of"] is not None
        and freshness["as_of"] < prev_as_of)
    if not snapshot_ok and not (mine or pool_ok):
        degraded.append(
            "快照过期/不一致，空轮判未知（"
            + teamlib.format_freshness("本轮快照", freshness) + "）")
    empty = judge_empty(mine, pool_ok, source_degraded,
                        snapshot_ok=snapshot_ok)
    # 4) 陈旧触发腿（ops#498）：world 年龄 >300 秒发 dispatch 触发
    # 生成侧重读。触发失败只记 degraded 出声，不改空轮判读（收件
    # 箱数据源与触发腿是两件事）；成功才写抑制状态，失败下轮重试
    # （其他成员门铃亦可补触发）。
    refresh_last = prev.get("world_refresh_last")
    want, why = world_refresh_decision(generated, now, refresh_last)
    generated_epoch = _epoch_or_none(generated)
    refresh = {"triggered": False, "status": None,
               "age_s": (None if generated_epoch is None
                         else now - generated_epoch),
               "reason": why}
    if want and dry_run:
        refresh["reason"] = why + "（dry-run 不发送）"
    elif want:
        try:
            ok, status = trigger_world_refresh(
                member, generated, now, transport=transport)
        except Exception as e:  # 传输异常出声，不拖垮门铃整轮
            ok, status = False, 0
            degraded.append(f"world 陈旧触发异常：{e}")
        refresh.update(triggered=ok, status=status)
        if ok:
            refresh_last = {"generated_at": generated, "at": now}
        elif status:
            degraded.append(
                f"world 陈旧触发失败 status={status}（{why}）")
    digest, added, gone = compare_inbox(prev.get("ids"), mine, pool_ok)
    summary = {
        "member": member, "at": now, "locked": False,
        "source": source, "world_stale": world_stale,
        "world_generated_at": generated,
        "freshness": freshness, "snapshot_id": snapshot,
        "quota_freshness": teamlib.freshness(now, "门铃本轮取数（subscription-status＋写戳响应头）", now),
        "org_facts": org_facts,
        "heartbeat": heartbeat, "capability": cap, "template": template_state(state_dir, member, now),
        "quota": report,
        "quota_route": teamlib.quota_route_text(member, report, now),
        "interval_min": teamlib.wake_interval_min(member, report, now), "mine": len(mine), "pool_claimable": len(pool_ok),
        "empty_round": empty, "inbox_digest": digest,
        "added": added, "gone": gone, "world_refresh": refresh,
        "obligations": [{"id": o.get("id"), "kind": o.get("kind"),
                         "target": o.get("target")}
                        for o in mine + pool_ok],
        "degraded": degraded, "dry_run": dry_run,
    }
    if degraded:
        append_log(state_dir, member,
                   {"at": now, "source": source, "degraded": degraded})
    if not dry_run:
        save_state(state_dir, member,
                   {"digest": digest, "at": now, "source": source,
                    "snapshot_id": snapshot,
                    "snapshot_as_of": freshness["as_of"],
                    "snapshot_source": source,
                    "world_refresh_last": refresh_last,
                    "ids": sorted({o.get("id") for o in mine + pool_ok
                                   if o.get("id")})})
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="门铃脚本（ops#307）")
    ap.add_argument("--as", dest="member",
                    default=os.environ.get("TEAM_USER", ""))
    ap.add_argument("--root",
                    default=flags.get("TEAM_CLONE") or ".")
    ap.add_argument("--state-dir", default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="不写心跳/状态，只判读（演练用）")
    ap.add_argument("--no-heartbeat", action="store_true")
    ap.add_argument("--brief-ver-verified", default="")
    ap.add_argument("--board-read", choices=("full", "text-only"),
                    default="")
    ap.add_argument("--shell", choices=("ok", "blocked"), default="")
    ap.add_argument("--capability-slugs", default=None,
                    help="本人持有能力 slug 清单（逗号分隔，自报落戳；"
                         "缺省沿用上一戳，空串清除）")
    ap.add_argument("--install-plan", action="store_true",
                    help="只输出统一安装按身份选件（JSON）")
    args = ap.parse_args(argv)
    if not _MEMBER.match(args.member or ""):
        print("doorbell: --as 须为 bai+数字代号", file=sys.stderr)
        return 2
    if args.install_plan:
        print(json.dumps(install_plan(args.member),
                         ensure_ascii=False, sort_keys=True))
        return 0
    summary = run(
        args.member, root=args.root, state_dir=args.state_dir,
        dry_run=args.dry_run, no_heartbeat=args.no_heartbeat,
        capability={"board_read": args.board_read,
                    "shell": args.shell,
                    "brief_ver_verified": args.brief_ver_verified,
                    "capability_slugs": args.capability_slugs})
    _fr = teamlib.format_freshness(
        "快照", summary.get("freshness") or {})
    if summary.get("locked"):
        print(f"门铃 · {args.member} · 已有实例在跑，本轮跳过（单实例锁）")
    elif summary["empty_round"] is True:
        print(f"门铃 · {args.member} · 无义务（空轮，{_fr}）")
    elif summary["empty_round"] is None:
        print(f"门铃 · {args.member} · 收件箱 unknown（degraded/"
              f"快照过期或不一致，不判空轮，{_fr}）")
    else:
        print(f"门铃 · {args.member} · 本人义务 {summary['mine']}、"
              f"可认领池义务 {summary['pool_claimable']}（{_fr}）")
    if summary.get("world_stale"):
        print("WORLD_STALE=1（world 过期/缺失响亮报红："
              "不本地现算、不产出义务清单冒充新鲜）",
              file=sys.stderr)
    print("WORLD_STALE=" + ("1" if summary.get("world_stale")
                            else "0"))
    empty = summary.get("empty_round")
    print("EMPTY_ROUND=" + ("unknown" if empty is None
                            else "1" if empty else "0"))
    print(f"INBOX_DIGEST={summary.get('inbox_digest', '')}")
    _tpl = summary.get("template") or {}
    print(f"TEMPLATE_VER={_tpl.get('template_ver') or 'none'}")
    print(f"TEMPLATE_SRC={_tpl.get('template_src') or 'none'}")
    print("DOORBELL_JSON " + json.dumps(summary, ensure_ascii=False,
                                        sort_keys=True))
    hb = summary.get("heartbeat") or {}
    if not args.dry_run and not args.no_heartbeat \
            and not summary.get("locked") and hb.get("written") is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
