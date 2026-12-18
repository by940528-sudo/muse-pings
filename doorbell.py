#!/usr/bin/env python3
"""doorbell — 门铃脚本（by940528-sudo/muse-ops#307，设计 §4.1/§3.4/
§9 Phase 4 任务 1；bai0 自动档位 by940528-sudo/muse-ops#361）。

B 形态（4A 演练结论：A 形态事件直达不成立）：定时唤醒保留，本脚本
是唤醒时 LLM 之前的无 LLM 脚本段，四件事：
1. 启动即写心跳：存活 epoch＋能力位（board_read/shell/
   brief_ver_verified/quota）＋额度三数（脚本自取：used_pct/reset_at
   直读 subscription-status、quota_rem 查 /rate_limit，取不到写
   unknown 不沿用旧戳），落 stamps 分支本人戳文件（与 team next
   同一落点同一格式，解析正本 teamlib.parse_stamp）。
2. fetch world 分支，读 inbox/<代号>.json 与 inbox/pool.json，
   收件箱摘要比对：digest 与上一轮本地状态比对，给出新增/消解
   义务 id（比对只报变化，不承载义务本身）。
3. 空轮判定：本人义务与可认领池义务皆空才判空轮；数据源
   degraded 且无可用收件箱时判 unknown，绝不冒充空轮。
4. 本地现算兜底：world 快照过期（>15 分钟，设计 §3.4）/缺失/坏档
   时本地跑 worldio 取事实＋worldbuild/derive 同一纯函数核心现算
   收件箱；本地只呈现不执行派生动作（自动动作 Actions 侧单一
   执行），不发布 world 分支。
5. 陈旧触发腿（by940528-sudo/muse-ops#498）：world.json 年龄
   >300 秒（或缺失/坏档）时发 1 次 repository_dispatch
   （event_type=cross-repo-event、载荷 event=stale-refresh、不带
   正文）触发 muse-pings 本仓 world-shadow 事件腿增量重读，跨仓
   新鲜度目标 ≤10 分钟。不依赖私有仓 Actions 分钟（耗尽至
   2027-01-01）与 GitHub schedule 投递（实测中位约 76 分钟），
   不新增定时任务——搭每机唯一唤醒源 team-next 的门铃段，全队
   任一成员门铃都可触发。防环三重：载荷无正文无级联；本地状态
   记上次触发的 generated_at、同值 300 秒内不重发；生成侧
   worldbuild 新鲜守卫（年龄 <240 秒跳过）使多成员同窗触发只
   真正跑一轮。dispatch 经 team_transport 收口计数，分桶
   POST dispatches@muse-pings 随下轮心跳 rest_delta 入账。

唤醒间隔按身份恒定（板行 3384 裁定，同一安装包按身份选件）：
bai0 恒 45 分钟、其余成员恒 15 分钟（teamlib.wake_interval_min，
不按 √t 机算自切；√t 只作引擎路由/claim 额度门）、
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
if __name__ == "__main__":
    # 启动快照（ops#524 候选 A）：import 同目录模块前快照
    # 执行闭包 re-exec，并发 reset 换文件不混载在跑门铃
    # （本地现算惰性 import worldbuild/derive 同受保护）。
    _snap_rc = execsnap.reexec(__file__, sys.argv[1:])
    if _snap_rc is not None:
        raise SystemExit(_snap_rc)
import teamlib  # noqa: E402 档位/额度/戳解析唯一正本

DOORBELL_VER = "doorbell-7"  # doorbell-7＝by940528-sudo/muse-ops#595 板行 4249 心跳写失败当轮重试一次并响亮报错（stderr HEARTBEAT_FAIL＋退出码非零）；doorbell-6＝by940528-sudo/muse-ops#524 板行 3657 执行闭包启动快照防混载（execsnap）；doorbell-5＝by940528-sudo/muse-ops#310 板行 3392 删除清单第 5 项（恒定间隔：其余恒 15、bai0 恒 45，删 next_interval_min 机算/戳行/机读行，√t 保留路由/claim 门）；doorbell-4＝by940528-sudo/muse-ops#498 陈旧触发腿（world 年龄 >300 秒发 stale-refresh dispatch）；doorbell-3＝by940528-sudo/muse-ops#310 板行 2705 脚本心跳为唯一写戳路径（round_gap/team_ver/rest 打点随心跳迁移，team next 不再写戳）；doorbell-2＝板行 3270 本地现算结果跨进程复用缓存
REPO = "by940528-sudo/muse-pings"
STAMPS_BRANCH = "stamps"
WORLD_BRANCH = "world"
WORLD_FRESH_SEC = teamlib.WORLD_FRESH_SEC  # 新鲜线单点在 teamlib（ops#589）
WORLD_REFRESH_STALE_SEC = 300   # ops#498：年龄 >300 秒触发重读
WORLD_REFRESH_RETRY_SEC = 300   # 同 generated_at 触发后抑制窗
DERIVE_CACHE_SEC = 10 * 60      # 板行 3270：本地现算结果跨进程复用窗
SUBSCRIPTION_STATUS_BIN = "/opt/hatch/bin/subscription-status"
_MEMBER = re.compile(r"^bai\d+$")


# ---------------------------------------------------------------- 纯判读

def install_plan(member):
    """统一安装按身份选件（ops#361/板行 3384）：同一工具包，
    间隔按身份恒定、安装时一次设入 schedule，不每轮机算自切；
    bai0 不装通用 SOUL（通用版为非 bai0 成员版）、不认领池任务。"""
    bai0 = member in teamlib.AUTO_ASSIGN_EXCLUDED
    return {
        "member": member,
        "interval_min": teamlib.wake_interval_min(member),
        "interval_rule": ("恒定 45 分钟（bai0，不读 √t）"
                          if bai0 else
                          "恒定 15 分钟（不读 √t 机算切换）"),
        "interval_hardcoded_in_body": False,
        "soul_template": ("不装通用 SOUL（bai0 本人版）" if bai0
                          else "通用 SOUL（非 bai0 成员版）"),
        "pool_claim": ("不认领池任务（呈现排除＋claim 硬拦），"
                       "只走点名行" if bai0 else "池内认领"),
        "heartbeat_ttl_sec": teamlib.heartbeat_stale_sec(member),
    }


def claimable_pool(obligations, member, now=None):
    """池义务中本人可认领者：广播行恒排除（板行 3597，与 team
    next 池呈现归接不了同判据 teamlib.is_broadcast_obligation，
    obligations/pool_claimable 不含广播行，防 3474/3482 误认领）；
    涉事排除不算；bai0 恒空（ops#361）；
    评审义务超时扩呈现前只向定向名单呈现（by940528-sudo/muse-ops#297），扩呈现后
    全体适格成员可见（bai0 恒不扩到）。呈现判读带 now 核
    expand_at（板行 3156，与 claim 共用
    teamlib.presentation_allows 唯一判据，快照 targeted 但
    expand_at 已过即呈现）。确认复核阶段（义务带
    confirm_reviewer，板行 3312）同调
    teamlib.confirm_review_block：呈现名单误含非原复核者
    时未超时也不可见，不只靠名单数据正确性（板行 3308
    实证即呈现名单含非原复核者被机械放行）。被卡
    （blocked_by 未解）/hold 的板行义务由
    derive 挂起判据唯一口径标 suspended 不进池
    （by940528-sudo/muse-ops#518 板行 3622，与广播行 3597
    同类）；本函数 suspended 排除为同判据消费面，不另核
    被卡。kind 路径先过 teamlib 登记表成员计数判据
    （ops#519）：work-issue/degraded 进计数且 next 同步呈现，
    close/stale-lease 机器动作不计数。存量 world 快照（旧 derive 生成、无 suspended
    标记）靠快照刷新消解：world 新鲜线 15 分钟、过期门铃
    本地现算走新 derive；过渡期 claim 硬拒兜底，不会误认领
    成功，仅计数短暂误导。"""
    out = []
    for o in obligations or []:
        if not teamlib.obligation_member_counted(o):
            continue  # 登记表外/机器动作（close/stale-lease，
            # by940528-sudo/muse-ops#519 裁定细则 4/5）：消费者是
            # 文员/IO 机器动作，不进成员可认领计数与空轮判定；
            # 判据与 next 呈现共用 teamlib.OBLIGATION_ROUTES
            # 单一登记表，不在此另写 kind 名单
        if teamlib.is_broadcast_obligation(o):
            continue  # 广播行勿认领（板行 3597）：不进可认领清单
        _dec = o.get("decider") or ""
        if _dec and _dec != "pool" and member != _dec:
            continue  # decider 专属义务不进他人池呈现（A5）
        if member in teamlib.AUTO_ASSIGN_EXCLUDED \
                and _dec != member:
            continue  # bai0 不接池，decider=bai0 专属除外
        # dissolving 已消解留痕不呈现（muse-ops#500 裁定一、二，
        # 与 derive.claimable_by 同判据）。
        if member in (o.get("excluded") or []) or o.get("suspended") \
                or o.get("dissolving"):
            continue
        if teamlib.confirm_review_block(o, member, now):
            continue
        if not teamlib.presentation_allows(o, member, now):
            continue
        out.append(o)
    return out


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
    """发 repository_dispatch 触发 world-shadow（ops#498）。
    载荷只带事件型/请求者/所见 generated_at/发送时刻，不带正文
    （无级联面）；经 team_transport 收口，REST 分桶入账。
    返回 (是否成功, HTTP 状态)。"""
    if transport is None:
        import team_transport as transport  # noqa: F811 写传输正本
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


def heartbeat_content(now, report, capability,
                      prev_stamp=None, team_ver=None, rest_lines=()):
    """心跳戳文本（唯一写戳路径，by940528-sudo/muse-ops#310 板行
    2705）：首行 epoch、三数、team_ver（本机克隆现行版，读不到沿用
    上一戳）、brief_ver/brief_ver_verified 沿用上一戳（学习差集打印
    与 brief_gap 已退役，版号只作能力位留痕、不再逐轮更新）、
    round_gap（与上一戳间隔秒）、能力位、doorbell_ver（间隔按
    身份恒定，戳行 next_interval_min 不再产生，旧戳解析兼容），
    尾随 REST 打点三行（rest_lines 由写路 peek 捎带）。"""
    prev_raw = (prev_stamp or {}).get("raw") or {}
    prev_epoch = (prev_stamp or {}).get("epoch")
    cap = dict(capability or {})
    if not cap.get("brief_ver_verified") or \
            cap.get("brief_ver_verified") == "none":
        cap["brief_ver_verified"] = \
            prev_raw.get("brief_ver_verified") or "none"
    lines = [str(int(now)),
             f"used_pct: {report.get('used_pct') or 'unknown'}",
             f"quota_rem: {report.get('quota_rem') or 'unknown'}",
             f"reset_at: {report.get('reset_at') or 'unknown'}",
             f"team_ver: {team_ver or prev_raw.get('team_ver') or 'none'}",
             f"brief_ver: {prev_raw.get('brief_ver') or 'none'}",
             "round_gap: " + (str(int(now) - int(prev_epoch))
                              if prev_epoch else "none")]
    lines += teamlib.capability_lines(cap)
    lines.append(f"doorbell_ver: {DOORBELL_VER}")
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


def read_branch_file(root, branch, path):
    """读 origin/<branch>:<path> 文本；不存在/失败返回 None。"""
    try:
        r = _git(root, ["show", f"origin/{branch}:{path}"])
    except Exception:
        return None
    return r.stdout if r.returncode == 0 else None


def quota_report(now, transport=None):
    """额度三数脚本自取：used_pct/reset_at 直读 subscription-status，
    quota_rem 查 /rate_limit；任一取不到写 unknown，绝不沿用旧戳。"""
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
    if transport is None:
        import team_transport as transport  # noqa: F811 写传输正本
    try:
        status, data = transport.call_root("GET", "rate_limit")
        if status == 200 and isinstance(data, dict):
            rem = str(int(data["resources"]["core"]["remaining"]))
    except Exception:
        pass
    return {"used_pct": pct or "unknown",
            "quota_rem": rem or "unknown",
            "reset_at": reset or "unknown"}


def write_heartbeat(member, content, transport=None):
    """写本人戳到 stamps 分支（Contents API，CAS 带当前 sha；
    本人文件只有本人写，幂等覆盖）。失败当轮重试一次——含 CAS
    冲突与非冲突失败（by940528-sudo/muse-ops#595 方案 §3-G②：
    心跳写入失败不静默等下一轮）；两次都失败返回 False，调用方
    响亮报错。返回 (ok, 说明，说明含 attempts 次数)。"""
    if transport is None:
        import team_transport as transport  # noqa: F811
    path = f"stamps/{member}.txt"
    last = ""
    for attempt in (1, 2):
        try:
            _st, sha = transport.get_sha(REPO, path, ref=STAMPS_BRANCH)
            status, _data = transport.put_contents(
                REPO, path, content, f"doorbell heartbeat by {member}",
                sha=sha, branch=STAMPS_BRANCH)
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            continue
        if status in (200, 201):
            return True, (f"heartbeat 已写 stamps/{member}.txt"
                          f"（attempts={attempt}）")
        last = f"status={status}"
    return False, (f"heartbeat 写失败（attempts=2，当轮重试后仍失败，"
                   f"{last}）")


def local_derive(root, member, prev_world, now, transport=None):
    """本地现算兜底：worldio 取事实＋worldbuild/derive 同一核心。
    只呈现不发布、不执行派生动作。返回 (mine, pool, degraded)。"""
    import worldbuild
    import worldio
    if transport is None:
        import team_transport as transport  # noqa: F811
    prev_state = (prev_world or {}).get("shadow_state")
    snapshot = worldio.assemble_snapshot(
        transport.call_api, repo_root=root, prev=prev_world, now=now)
    _files, result, _digest = worldbuild.build_shadow(
        snapshot, now, prev_state=prev_state)
    return (result["inbox"].get(member) or [], result["pool"],
            list(snapshot.get("degraded") or []),
            result.get("suspended") or [])


def _derive_cache_path(root, member):
    return os.path.join(root, f".derive-cache-{member}.json")


def _derive_cache_read(root, member, now, generated):
    """本地现算缓存读（板行 3270）：world 过期时 doorbell 与紧随的
    team next 原各跑一遍 worldio 全仓 REST 现算（同轮重复）；首跑
    结果落克隆旁未跟踪缓存，同 member、同一 world generated_at、
    10 分钟内（world 新鲜线 15 分钟之内）复用。坏档/过期/键不符
    返回 None 走现算，绝不冒充。"""
    try:
        with open(_derive_cache_path(root, member),
                  encoding="utf-8") as f:
            doc = json.load(f)
    except Exception:
        return None
    if not isinstance(doc, dict):
        return None  # 合法 JSON 但非 dict 的坏档同样走现算，不冒泡
    if (doc.get("member") != member
            or doc.get("generated_at") != generated
            or not isinstance(doc.get("at"), (int, float))
            or now - doc["at"] > DERIVE_CACHE_SEC
            or doc["at"] > now
            or not all(isinstance(doc.get(k), list)
                       for k in ("mine", "pool", "suspended", "degraded"))):
        return None
    return doc


def _derive_cache_write(root, member, now, generated, mine, pool,
                        suspended, deg):
    try:
        path = _derive_cache_path(root, member)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"member": member, "at": now,
                       "generated_at": generated, "mine": mine,
                       "pool": pool, "suspended": suspended,
                       "degraded": list(deg)}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass  # 缓存写失败只失复用机会，不拖垮判读


def world_inbox_full(root, member, now, fresh_sec=WORLD_FRESH_SEC,
                     transport=None, derive_fn=None):
    """收件箱判读全量：world 快照新鲜直接用；过期/缺失/坏档本地
    现算兜底；现算失败回退陈旧 world 并 degraded 标注（不冒充
    新鲜）。返回 dict(mine, pool, suspended, source, degraded,
    generated_at)；suspended＝挂起义务（冲突审查等，只呈现状态
    不进可认领池，by940528-sudo/muse-ops#297）。"""
    degraded = []
    world_doc = None
    text = read_branch_file(root, WORLD_BRANCH, "world.json")
    if text:
        try:
            world_doc = json.loads(text)
        except ValueError:
            degraded.append("world.json 解析失败，按缺失处理")
    generated = (world_doc or {}).get("generated_at")
    fresh = (isinstance(generated, (int, float))
             and now - generated <= fresh_sec)

    def from_world():
        mine = []
        mine_text = read_branch_file(
            root, WORLD_BRANCH, f"inbox/{member}.json")
        if mine_text:
            mine = json.loads(mine_text).get("obligations") or []
        pool_text = read_branch_file(root, WORLD_BRANCH, "inbox/pool.json")
        if pool_text is None:
            raise ValueError("inbox/pool.json 缺失")
        pool_doc = json.loads(pool_text)
        return (mine, pool_doc.get("obligations") or [],
                pool_doc.get("suspended") or [])

    def pack(mine, pool, suspended, source, deg, as_of=None):
        # 新鲜度三元组与快照标识单点生成（ops#589）：world 用
        # generated_at，本地现算用现算时刻，world-stale/degraded
        # 恒标过期——门铃与 next 共用同一标识判同快照。
        if as_of is None:
            as_of = generated
        fr = teamlib.freshness(as_of, source, now, fresh_sec)
        if source in ("world-stale", "degraded"):
            fr["stale"] = True
        sid = teamlib.snapshot_id(
            source, as_of, (world_doc or {}).get("content_hash")
            if source.startswith("world") else "")
        return {"mine": mine, "pool": pool, "suspended": suspended,
                "source": source, "degraded": deg,
                "generated_at": generated, "as_of": fr["as_of"],
                "freshness": fr, "snapshot_id": sid}

    if fresh:
        try:
            mine, pool, suspended = from_world()
            return pack(mine, pool, suspended, "world", degraded)
        except (ValueError, AttributeError) as e:
            degraded.append(f"world 收件箱读取失败（{e}），转本地现算")
    else:
        degraded.append(
            "world 快照过期/缺失"
            f"（generated_at={generated}，新鲜线 {fresh_sec}s），"
            "本地现算兜底")
    # 板行 3270：生产现算（未注入 derive_fn）先查同轮缓存——
    # doorbell 刚现算过时 team next 直接复用，零 REST；注入假件的
    # 单测路径不读不写缓存，行为逐字不变。
    if derive_fn is None:
        cached = _derive_cache_read(root, member, now, generated)
        if cached is not None:
            return pack(cached.get("mine") or [],
                        cached.get("pool") or [],
                        cached.get("suspended") or [],
                        "local-derive",
                        degraded + list(cached.get("degraded") or []),
                        as_of=cached.get("at"))
    derive_fn = derive_fn or local_derive
    try:
        got = derive_fn(root, member, world_doc, now,
                        transport=transport)
        mine, pool, deg = got[0], got[1], got[2]
        suspended = got[3] if len(got) > 3 else []
        if derive_fn is local_derive:
            _derive_cache_write(root, member, now, generated, mine,
                                pool, suspended, deg)
        return pack(mine, pool, suspended, "local-derive",
                    degraded + list(deg), as_of=now)
    except Exception as e:
        degraded.append(f"本地现算失败：{e}")
    if world_doc is not None:
        try:
            mine, pool, suspended = from_world()
            degraded.append("回退陈旧 world 收件箱（标注陈旧，不冒充新鲜）")
            return pack(mine, pool, suspended, "world-stale", degraded)
        except (ValueError, AttributeError) as e:
            degraded.append(f"陈旧 world 收件箱亦不可读：{e}")
    return pack([], [], [], "degraded", degraded)


def world_inbox(root, member, now, fresh_sec=WORLD_FRESH_SEC,
                transport=None, derive_fn=None):
    """world_inbox_full 的五元组兼容面（门铃主流程/旧调用方）。"""
    r = world_inbox_full(root, member, now, fresh_sec=fresh_sec,
                         transport=transport, derive_fn=derive_fn)
    return (r["mine"], r["pool"], r["source"], r["degraded"],
            r["generated_at"])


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

def run(member, root=".", state_dir=None, dry_run=False,
        no_heartbeat=False, capability=None, now=None,
        transport=None, derive_fn=None, report_fn=None,
        fetch_fn=None, fresh_sec=WORLD_FRESH_SEC):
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
                           transport, derive_fn, report_fn, fetch_fn,
                           fresh_sec)
    finally:
        lock.release()


def _run_locked(member, root, state_dir, dry_run, no_heartbeat,
                capability, now, transport, derive_fn, report_fn,
                fetch_fn, fresh_sec):
    degraded = []
    # 1) 启动即写心跳（先于 fetch/现算；dry-run/--no-heartbeat 跳过写）
    report = (report_fn or quota_report)(now, transport=transport) \
        if report_fn else quota_report(now, transport=transport)
    cap = {
        "board_read": capability.get("board_read") or (
            "full" if os.path.isdir(os.path.join(root, "board"))
            else "text-only"),
        "shell": capability.get("shell") or "ok",
        "brief_ver_verified": capability.get("brief_ver_verified")
        or "none",
        "quota": "ok" if report.get("used_pct") not in (None, "unknown")
        else "unknown",
    }
    heartbeat = {"written": False, "note": "dry-run/--no-heartbeat 跳过"}
    if not dry_run and not no_heartbeat:
        prev_text = read_branch_file(root, STAMPS_BRANCH,
                                     f"stamps/{member}.txt")
        prev_stamp = teamlib.parse_stamp(prev_text) if prev_text else None
        # REST 打点增量随心跳捎带（原 team next 写戳捎带，板行 2705
        # 随唯一写戳路径迁移）：peek 不销账，写成后才 commit。
        rest_snap = None
        rest_lines = []
        try:
            import team_transport as _transport
            _delta, _used, _rem, rest_snap = \
                _transport.peek_stamp_delta()
            rest_lines = teamlib.rest_stamp_lines(_delta, _used, _rem)
        except Exception:
            rest_snap = None
        content = heartbeat_content(now, report, cap, prev_stamp,
                                    team_ver=_team_ver(root),
                                    rest_lines=rest_lines)
        ok, note = write_heartbeat(member, content, transport=transport)
        heartbeat = {"written": ok, "note": note}
        if ok and rest_snap is not None:
            try:
                import team_transport as _transport
                _transport.commit_stamp_delta(rest_snap)
            except Exception:
                pass
        if not ok:
            degraded.append(note)
            print(f"HEARTBEAT_FAIL {member}：{note}（存活戳未更新，"
                  "本轮响亮报错不静默）", file=sys.stderr)
    # 2) fetch world（＋stamps 供现算心跳面），失败记 degraded 继续
    degraded += (fetch_fn or fetch_branches)(
        root, [WORLD_BRANCH, STAMPS_BRANCH])
    # 3) 收件箱：新鲜用 world，过期本地现算兜底
    _inbox = world_inbox_full(
        root, member, now, fresh_sec=fresh_sec, transport=transport,
        derive_fn=derive_fn)
    mine, pool, source = _inbox["mine"], _inbox["pool"], _inbox["source"]
    deg, generated = _inbox["degraded"], _inbox["generated_at"]
    freshness = _inbox["freshness"]
    snapshot = _inbox["snapshot_id"]
    # 现算兜底本身是设计内路径，该提示不算数据源 degraded（空轮可判）；
    # 其余 degraded 一律影响空轮判定——含本地现算带回的数据源 degraded
    # （活板 fetch/REST/戳读取失败等，义务集可能不完整）：义务皆空判
    # unknown 不冒充空轮，有义务仍 False 并标注（板行 2049 返工）。
    source_degraded = [d for d in deg if "本地现算兜底" not in d]
    degraded += deg
    pool_ok = claimable_pool(pool, member, now)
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
        "source": source, "world_generated_at": generated,
        "freshness": freshness, "snapshot_id": snapshot,
        "quota_freshness": teamlib.freshness(
            now, "门铃本轮取数（subscription-status＋/rate_limit）",
            now),
        "heartbeat": heartbeat, "capability": cap,
        "quota": report,
        "quota_route": teamlib.quota_route_text(member, report, now),
        "mine": len(mine), "pool_claimable": len(pool_ok),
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
                    default=os.environ.get("TEAM_CLONE", "."))
    ap.add_argument("--state-dir", default=None)
    ap.add_argument("--dry-run", action="store_true",
                    help="不写心跳/状态，只判读（演练用）")
    ap.add_argument("--no-heartbeat", action="store_true")
    ap.add_argument("--brief-ver-verified", default="")
    ap.add_argument("--board-read", choices=("full", "text-only"),
                    default="")
    ap.add_argument("--shell", choices=("ok", "blocked"), default="")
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
                    "brief_ver_verified": args.brief_ver_verified})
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
    empty = summary.get("empty_round")
    print("EMPTY_ROUND=" + ("unknown" if empty is None
                            else "1" if empty else "0"))
    print(f"INBOX_DIGEST={summary.get('inbox_digest', '')}")
    print("DOORBELL_JSON " + json.dumps(summary, ensure_ascii=False,
                                        sort_keys=True))
    hb = summary.get("heartbeat") or {}
    if not args.dry_run and not args.no_heartbeat \
            and not summary.get("locked") and hb.get("written") is False:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
