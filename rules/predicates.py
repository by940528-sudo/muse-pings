#!/usr/bin/env python3
"""rules.predicates — 判据单点（ops#653 文员拆解：判据入 rules）。

纯判读层：动作判据、行与事件谓词、常量与正则。文本事实解析单点在
schema（查询面 gh.entity 同引）；输入规范化事实、输出判定，不产动作、不写任何东西；动作在
reconciler 各类，关单判据在 rules.close。
"""

import json
import os
import re
import sys
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import schema  # noqa: E402
import teamlib  # noqa: E402
from schema import (  # noqa: E402  文本事实解析单点（ops#612 R4）
    clean_body, find_command, has_command, parse_machine_line,
    parse_rework_done, parse_signer, parse_verdict, _INLINE_CODE_RE,
)
import bookkeep  # noqa: E402
import gh  # noqa: E402
from rules.policy import (  # noqa: E402 阈值单点
    SCAN_CYCLE_SEC, SLASH_SCAN_WINDOW_SEC, T1_SEC, TRANSFER_TTL_SEC)


PREFIX = "[clerk]"


JST = teamlib.JST


MECH_RE = re.compile(r"关闭条件\s*[:：]\s*机械|auto-close\s*:\s*yes", re.I)


# T1_SEC 戳新鲜判据：定义在 rules.policy（阈值单点），上方导入。



BLOCKED_OBJ_RE = re.compile(r"^@?(" + teamlib.MEMBER_SHAPE + r"|#?\d+)$")


DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(h|小时|m|分钟|d|天)$")




def log(msg):
    print(f"{PREFIX} {msg}", flush=True)


def jst(ts):
    return datetime.fromtimestamp(ts, tz=JST).strftime("%Y-%m-%d %H:%M JST")


# 评审链派生单轨（by940528-sudo/muse-ops#300 子单 2D-A 删回滚开关）：
# review/rework/re-review 义务恒由 derive 派生进收件箱与池（认领时
# team claim <ref> 落租约行），文员不预落待审/返工/复审/CI 返工/
# 审催行；存量行收尾、销重与对账其余职责保留。


# B 级提议行/无板行检出行同种检测单点在 teamlib
# （is_b_proposal_row/is_norow_check_row，ops#611 R3）：derive
# 待关/B 级判据与文员动作判据共用，本模块不再留一份。


# ---------- 额度线函数（收敛稿 §1 软档，用户 2026-12-10 02:45 JST 补充） ----------

# 额度判据正本 teamlib.quota_allows_new_work，调用方直引（R4 删别名；
# auto_assign_eligible 生产无调用方，随别名同批删除，ops#93 登记）。


def _members(rows, stamps=None):
    """本轮人员集合现算（teamlib.derive_members 唯一推导）：计划层
    校验成员身份一律用它，新人落戳／落行即入集，不读静态名单。"""
    return teamlib.derive_members(rows, (stamps or {}).keys())



def parse_duration(text):
    """期限文本 -> 秒：4h / 30m / 1d / 2小时 / 90分钟；解析失败返回 None。"""
    m = DURATION_RE.match((text or "").strip())
    if not m:
        return None
    n = float(m.group(1))
    return int(n * {"h": 3600, "小时": 3600, "m": 60, "分钟": 60, "d": 86400, "天": 86400}[m.group(2)])


def fmt_duration(sec):
    if sec % 86400 == 0:
        return f"{sec // 86400}d"
    if sec % 3600 == 0:
        return f"{sec // 3600}h"
    if sec % 60 == 0:
        return f"{sec // 60}分钟"
    return f"{sec}秒"


def parse_ask(body):
    """`/ask @对象 所求一句 ｜ 默认：…… ｜ 期限：4h`；默认与期限可省（默认无、期限 4h）。
    只认行首命令（find_command），引用/代码块/句中提及不触发。"""
    rest = find_command(body, "/ask")
    if rest is None:
        return None
    segs = [s.strip() for s in re.split(r"[｜|]", rest)]
    m0 = re.match(r"@(\S+)\s+(.+)$", segs[0], re.S)
    if not m0:
        return None
    out = {"target": m0.group(1), "request": " ".join(m0.group(2).split()),
           "default": None, "deadline_sec": 4 * 3600}
    for s in segs[1:]:
        dm = re.match(r"默认\s*[:：]\s*(.+)$", s, re.S)
        if dm:
            out["default"] = " ".join(dm.group(1).split())
            continue
        tm = re.match(r"期限\s*[:：]\s*(.+)$", s, re.S)
        if tm:
            d = parse_duration(tm.group(1))
            if d:
                out["deadline_sec"] = d
    return out


def parse_blocked(body):
    """`/blocked 对象或单号 ｜ 到期动作`（收敛稿 §4）：合法等待登记。

    对象＝代号（bai+数字，可带 @）或单号（#NNN 或 NNN，含板行号）；
    到期动作必填——它是等待的出口，缺了登记就没有到期可执行。
    返回 {"object", "action"}；action 为 None 表示缺到期动作；格式无法解析返回 None。"""
    rest = find_command(body, "/blocked")
    if rest is None:
        return None
    segs = [s.strip() for s in re.split(r"[｜|]", rest)]
    if not segs or not segs[0]:
        return None
    obj = segs[0].split()[0]
    if not BLOCKED_OBJ_RE.match(obj):
        return None
    action = " ".join(" ｜ ".join(segs[1:]).split()) if len(segs) > 1 else None
    return {"object": obj.lstrip("@"), "action": action or None}


# 戳/板行解析正本 facts（parse_stamp/load_stamps_dir/next_row_id/
# parse_board/load_board_dir），调用方直引 facts（R4 删别名转发）。


def thread_ref(ev):
    """事件所在线程的规范 ref（teamlib.make_ref，唯一实现）。"""
    return teamlib.make_ref(ev["repo"], ev["number"])




def _round_src_key(ev):
    """计轮来源键：来源评论 id（无 id 时退事件 key）。meta.rounds_src
    记已处理来源，同一评论重放 plan 层判重不再 +1（B2）。"""
    cid = ev.get("comment_id")
    return f"c{cid}" if cid is not None else f"k{ev.get('key')}"


ALLOWED_ASSOC = ("OWNER", "MEMBER", "COLLABORATOR")


def event_authorized(ev):
    """入口授权（外部评审 P0-5）：评论命令先验作者与仓的关系。
    author_association 在场时以它为准（OWNER/MEMBER/COLLABORATOR）；
    缺失（旧夹具）时退回登录名白名单：仓主账号或成员代号登录。"""
    assoc = ev.get("author_association")
    if assoc:
        return assoc in ALLOWED_ASSOC
    login = ev.get("author_login") or ev.get("author") or ""
    return (login == teamlib.ACCOUNT_LOGIN
            or bool(re.fullmatch(teamlib.MEMBER_SHAPE, login)))


# ---------- 动作规划（纯函数：事件 + 板行快照 -> 计划动作；不写任何东西） ----------

# 待审行判定单点 teamlib.is_review_row（ops#611 R3）：kind=review
# 优先、无 kind 回退标题首标记核心词（leading_mark_core）。原
# 本模块另有一份标题子串标记版（[审] 等任意位置命中、"审 " 前缀），
# 与 teamlib 首标记口径互相矛盾（正文提及 [审] 误认审查行、
# "审查：" 裸标记漏认），删之以 teamlib 单点为准。


def _needs_human_src(ev, tag, signer):
    """needs-human 来源键：ref＋署名＋来源评论 id。带评论 id 后
    同一评论重扫（含轮询扫描 3 小时窗内逐轮重扫）按 src 精确
    判重，建出的行 done 后也不重建；无评论 id 时退 ref＋署名。"""
    src = f"needs-human:{tag}:{thread_ref(ev)}:{signer}"
    cid = ev.get("comment_id")
    return f"{src}:c{cid}" if cid is not None else src


def _src_already_built(rows, src):
    """同 src 行已在板（含已 done）-> 该来源已建过行，不再建。"""
    return any(r.get("src") == src for r in rows)


def _handoff_srcs(meta):
    """meta.handoff_src -> 已处理 /handoff 来源评论键列表。"""
    return [t.strip() for t in (meta.get("handoff_src") or "").split(",")
            if t.strip()]


# ---------- Phase 3 斜杠命令（by940528-sudo/muse-ops#302，设计 §5/§9） ----------
# 命令与义务变更对应关系（留档，验收口径）：
#   /hold <原因>      本线程署名者行 meta hold 落痕 -> derive 该行
#                     work/stale-lease/unblock 义务 suspended，不进
#                     池建议/收件箱催办；回收动作改派/租约回收/SLA
#                     跳过 held 行。原因必填，缺了建行请补。
#   /ready            清除 hold -> 义务恢复呈现（claim 同样清 hold）。
#   /close [理由]     署名者本线程行置 done；无他人未 done 行时关本单
#                     ＋回执评论（幂等标记）。他人行在办只销自己行、
#                     等其余行主各自 /close，最后一手触发关单。PR
#                     线程不受理（合入/关闭走审查链）。close_when
#                     自动关单引擎属子单 3C，不在此重复。
#   /handoff [说明]   无 @对象＝回池（owner=pool、ready、gen+1、清
#                     租约/holder/hold）；/handoff @对象 说明＝交接
#                     给人（现行格式保留，见 reconcile_handoff）。
#   /done human:<事项> 落痕进行 meta.human_done（JSON 条目：who/item/
#                     by/src/at/ref 全称）-> derive human(谁:事项)
#                     谓词求值，供 close_when 消费。显式 who 只许
#                     本人，或 who=user 由 bai0 转达落痕。
# 共用规则：署名认 [baiN] 或 Agent: baiN 机读行（设计 §5）；挂行＝
# 本线程署名者未 done 行（doing 优先、同态最小行号，同 /blocked）；
# 来源评论标记与主体变更同批落进行 meta（EXP-0013），轮询扫描 3
# 小时窗重扫靠标记短路，不重复执行。扫描面复用快照已取评论
# （muse-ops 开放单、全仓开放 PR、muse-pings 开放单），零新增 REST；
# 现行四命令（/blocked /ask /round 及 /verdict 对账）扫描面不变。

def parse_command_signer(body):
    """斜杠命令署名：[baiN] 前缀或 Agent: baiN 机读行（设计 §5）。
    引用块/代码块里的署名不认（clean_body 同口径）。"""
    signer = parse_signer(body)
    if signer:
        return signer
    m = re.search(r"^Agent:\s*(" + teamlib.MEMBER_SHAPE + r")\s*$",
                  clean_body(body), re.M)
    return m.group(1) if m else None


def _cmd_src_key(ev):
    cid = ev.get("comment_id")
    return f"c{cid}" if cid is not None else None


def _meta_srcs(meta, key):
    return [t.strip() for t in (meta.get(key) or "").split(",")
            if t.strip()]


def _cmd_seen(rows, key, src_key):
    """来源评论已执行过该命令（标记在任一行 meta，含已 done 行）。"""
    return bool(src_key) and any(
        src_key in _meta_srcs(teamlib.parse_meta(r.get("meta", "")), key)
        for r in rows)


def _with_cmd_src(meta, key, src_key):
    if src_key:
        meta[key] = ",".join((_meta_srcs(meta, key) + [src_key])[-20:])
    return meta


def _signer_rows(ev, rows, signer):
    """本线程署名者未 done 行，doing 优先、同态最小行号。"""
    ref = thread_ref(ev)
    mine = [r for r in rows if r["ref"] == ref and r["state"] != "done"
            and r["owner"] == signer]
    mine.sort(key=lambda r: (0 if r["state"] == "doing" else 1, r["id"]))
    return mine


def _cmd_rest(body, name):
    """命令后同行文本：剥首部 ｜ 分隔、压空白；无命令返回 None。"""
    rest = find_command(body, name)
    if rest is None:
        return None
    return " ".join(rest.lstrip("｜| ").split())


# ---------- 第 3 步：定时扫描（老化／静默检出） ----------

ASK_ROW_RE = re.compile(r"^\[问\]\s*(.+?)\s*｜\s*默认：(.+?)\s*｜\s*期限：\S+（至 (\d{4}-\d{2}-\d{2} \d{2}:\d{2}) JST）")


def _epoch(s):
    try:
        return int(s or 0)
    except (TypeError, ValueError):
        return 0


def parse_ask_row(row):
    """把一行 /ask 行解析成 {request, default, deadline, defaulted, src}；
    非 /ask 行返回 None。列是正本（评审 P1-6/P1-10）：kind=ask 或带
    due 列的行读 due（到期 epoch）与 meta 的 default/defaulted；
    旧行无列时回退标题解析（[问] … ｜ 默认：… ｜ 期限：…（至 … JST））。
    默认「无」一律归一为 None（无默认到期不翻转，走告警，评审 P1-6）。"""
    meta = teamlib.parse_meta(row.get("meta", ""))
    # 只认 kind=ask 或无 kind 旧行：decide 等带 due 的行到期默认归 team
    # 回收动作（by940528-sudo/muse-ops#348），文员不误翻、不建否决行。
    if row.get("kind") == "ask" or (not row.get("kind") and row.get("due")):
        title = row["title"] or ""
        req = title[3:].strip() if title.startswith("[问]") else title
        req = req.split(" ｜ ")[0].strip()
        default = meta.get("default")
        if default in (None, "", "无"):
            default = None
        try:
            deadline = int(row.get("due") or 0) or None
        except ValueError:
            deadline = None
        return {"request": req, "default": default, "deadline": deadline,
                "defaulted": meta.get("defaulted") == "1"
                or "默认已生效" in title,
                "src": row.get("src") or ""}
    m = ASK_ROW_RE.match(row["title"] or "")
    if not m:
        return None
    try:
        dl = int(datetime.strptime(m.group(3), "%Y-%m-%d %H:%M")
                 .replace(tzinfo=JST).timestamp())
    except ValueError:
        return None
    default = m.group(2)
    if default in ("无", ""):
        default = None
    return {"request": m.group(1), "default": default, "deadline": dl,
            "defaulted": "默认已生效" in row["title"],
            "src": row.get("src") or ""}


# SCAN_CYCLE_SEC 定时扫描周期：定义在 rules.policy（阈值单点），上方导入；/ask 两轮无应答 = 已问行龄 >= 2 个周期。


# 静默行判定单点 teamlib.is_silence_row（ops#611 R3）：kind=silence
# 或 src=clerk-silence*，不靠标题含「静默」猜（原 _is_silence_row
# 标题回退与 teamlib 口径矛盾，标题含静默的实质行会被误豁免
# 静默检出的未阻塞活行判读，删之以单点为准）。


def _silence_ask_row(mine):
    for r in mine:
        if r.get("kind") == "silence":
            if teamlib.parse_meta(r.get("meta", "")).get("esc") != "1":
                return r
        elif r["title"].startswith("[问]") and "静默" in r["title"]:
            return r
    return None


def _silence_esc_row(live, name):
    for r in live:
        if r.get("kind") == "silence":
            m = teamlib.parse_meta(r.get("meta", ""))
            if m.get("esc") == "1" and m.get("member") == name:
                return r
        elif "静默升级" in r["title"] and name in r["title"]:
            return r
    return None


SILENCE_GRACE_MIN = 15  # 静默阈值宽限：阈值 = 期望间隔（身份常量）+ 宽限


# 成员名下无活行可挂时，静默问行/升级行的 ref 正本单。ops#198
# 已关单（2026-12-12）不换指：换任何一张单都只是把「正本单终
# 会关闭」延后，且常开单会让 done 静默行触发 zombie_issue。
# 整类修法在巡查侧：closed_issue_open_rows 豁免静默行
# （teamlib.is_silence_row，by940528-sudo/muse-ops#557 板行
# 4014），静默行挂已关单不再再生关单收尾行。
SILENCE_REF = "ops#198"


def _silence_threshold(st, name=None):
    """静默阈值（秒）与来源文案：期望间隔＋宽限，间隔按用量
    档位（其余 15/45、bai0 45/120，用户 2026-12-24 亲令；
    戳 raw 带额度字段才判慢档）。"""
    raw = (st or {}).get("raw") if isinstance(st, dict) else None
    at = (st or {}).get("epoch") if isinstance(st, dict) else None
    interval = teamlib.wake_interval_min(name, raw, at)
    if name in teamlib.AUTO_ASSIGN_EXCLUDED:
        thr_min = max(120, interval + 30)
        return thr_min * 60, (f"阈值 {thr_min} 分钟＝bai0 {interval} "
                              "分钟档放宽（ops#309/#361）")
    thr_min = interval + SILENCE_GRACE_MIN
    return thr_min * 60, (f"阈值 {thr_min} 分钟＝期望间隔 {interval} 分钟"
                          f"＋{SILENCE_GRACE_MIN} 分钟宽限")


def _branch_pushed_from_xrepo(ev):
    """跨仓快照 PR 头 -> {分支名: 最新头时刻 epoch}。gh.xrepo 快照
    pr_heads/pr_checks 带 head_branch＋ts（by940528-sudo/muse-ops
    #309）；无开放 PR 的分支不在面内，判读记 unknown 不送池。"""
    out = {}
    for data in ((ev or {}).get("xrepo") or {}).values():
        if not data or data.get("error"):
            continue
        for key in ("pr_heads", "pr_checks"):
            for info in (data.get(key) or {}).values():
                if not info or not info.get("head_branch"):
                    continue
                ts = _epoch(info.get("ts"))
                if not ts and info.get("ts"):
                    try:
                        from datetime import timezone as _tz
                        ts = int(datetime.strptime(
                            str(info["ts"]), "%Y-%m-%dT%H:%M:%SZ"
                        ).replace(tzinfo=_tz.utc).timestamp())
                    except ValueError:
                        ts = 0
                if ts and ts > out.get(info["head_branch"], 0):
                    out[info["head_branch"]] = ts
    return out


# ---------- transfer 暂存区清理（ops#87，T6） ----------

TRANSFER_DIR = "transfer"




TRANSFER_KEEP = ("README.md",)  # 永不清


# 命名契约（transfer/README.md）：<from>-to-<to>-<YYYYMMDDHHMM JST>-<slug>.<ext>
# 过期判据只认文件名内嵌时间戳，机械可判、不查 git 历史。
TRANSFER_NAME_RE = re.compile(
    r"^(bai\d+)-to-(bai\d+)-(\d{12})-"
    r"([A-Za-z0-9][A-Za-z0-9_-]*)\.([A-Za-z0-9]+)$")


def parse_transfer_name(name):
    """暂存文件名 -> {from,to,placed(epoch),slug}；不合规返回 None。
    from==to、时间戳非真实日期均不合规。"""
    m = TRANSFER_NAME_RE.match(name or "")
    if not m or m.group(1) == m.group(2):
        return None
    try:
        placed = int(datetime.strptime(m.group(3), "%Y%m%d%H%M")
                     .replace(tzinfo=JST).timestamp())
    except ValueError:
        return None
    return {"from": m.group(1), "to": m.group(2),
            "placed": placed, "slug": m.group(4)}




def _comment_epoch(c):
    ts = c.get("created_at") or ""
    try:
        return int(datetime.fromisoformat(
            ts.replace("Z", "+00:00")).timestamp())
    except (ValueError, TypeError):
        return None




BOOKKEEP_PER_RUN = 10  # 单轮状态块维护上限：存量补块分轮消化（熔断已删，此为单轮工作量节流）


# ---------- 第 4 步：跨仓对账（M7，2026-12-11） ----------

XREPO_REPOS = gh.XREPO_REPOS  # 派生自仓注册表（teamlib.REPO_REGISTRY）：对账范围全仓（见 reconcile_xrepo）


_xrepo_linked = gh.linked_issue_numbers  # 唯一正本，不另立解析


def _xrepo_expected_reviewer(ref_rows, author):
    """该 PR 当前审查链的审查人：活审查/复审行优先，其次最近的
    done 审查行；owner=pool（未认领）或作者本人（打回转移后）
    不算审查人。认不出返回 None——池行未认领时任一成员（作者
    除外）的 /verdict 都算数，与 reconcile_verdict 只认行 owner 的
    本仓口径互补（池行 verdict 在本仓事件路因署名非 pool 而
    noop，ops#197）。"""
    cands = [r for r in ref_rows if teamlib.is_review_row(r)
             and r["owner"] not in ("pool", author)]
    if not cands:
        return None
    cands.sort(key=lambda r: (r["state"] == "done",
                              -(r.get("updated") or 0)))
    return cands[0]["owner"]


def _xrepo_verdicts(comments, author, members, expected):
    """PR 评论 -> 有效 /verdict 列表（时刻升序）。有效＝格式可
    解析、附理由、署名是现算成员、非作者自审、评论作者与仓的
    关系过授权门（author_association 在场时判，缺失不拦——真实
    快照恒带该字段）、且署名与当前审查链审查人一致（expected
    为 None 时不限）。判读走 parse_verdict 唯一实现。"""
    out = []
    for c in comments or []:
        v = parse_verdict(c.get("body") or "")
        if not v or not v["reason"]:
            continue
        signer = parse_signer(c.get("body") or "")
        if not signer or signer not in members:
            continue
        assoc = c.get("author_association")
        if assoc and assoc not in ALLOWED_ASSOC:
            continue
        if author and signer == author:
            continue
        if expected and signer != expected:
            continue
        out.append({**v, "signer": signer, "cid": c.get("id"),
                    "ts": _iso_epoch(c.get("created_at"))})
    out.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
    return out


def _xrepo_row_covers(ref_rows, owner, mark, src, cid, sha7s, since_ts):
    """已有行是否已覆盖本次义务（文员自造行与手工兜底行同判，
    ops#197「手工兜底行已在板时不重落」）：同 ref 同 owner，且
    src 全等（文员行幂等键，done 亦算人工已处置不复活），或
    标题带 [返工]/[复审] 标记且含来源评论 id／相关头 sha7
    （手工行惯例写法），或标记行在事件时刻之后有更新（手工行
    未带 id/sha 时的兜底判据；上一轮的旧行更新时刻早于本轮
    事件，不误判覆盖）。"""
    for r in ref_rows:
        if r["owner"] != owner:
            continue
        if src and r.get("src") == src:
            return r
        title = r.get("title") or ""
        if mark not in title:
            continue
        if cid is not None and str(cid) in title:
            return r
        if any(s and s in title for s in sha7s):
            return r
        if since_ts and (r.get("updated") or 0) >= since_ts:
            return r
    return None


def _open_rework_rows(ref_rows, author):
    """同 PR 作者名下未 done 的 [返工] 行（文员行与手工行同判）。
    有此行＝返工尚未交件：期间推的新头是在途提交，不是交件。"""
    if not author:
        return []
    return [r for r in ref_rows
            if r["owner"] == author and r["state"] != "done"
            and "[返工]" in (r.get("title") or "")]


def _author_rereview_request(comments, author, since_ts=None,
                             head7="", head_ts=None, until_ts=None):
    """作者明确请复审的评论（返工交件信号之一，ops#401）：署名
    作者、正文带请复审/返工交件标记、时刻在打回之后（until_ts
    给定时不晚于该时刻，计轮回放用）；给了当前头时还须指向该头
    （正文含头 sha7，或评论时刻不早于头提交时刻），免旧交件帖
    放行其后又推的在途新头。返回评论 dict 或 None。"""
    if not author:
        return None
    for c in comments or []:
        body = c.get("body") or ""
        if parse_signer(body) != author:
            continue
        if not parse_rework_done(body):
            continue
        ts = _iso_epoch(c.get("created_at"))
        if since_ts and ts and ts <= since_ts:
            continue
        if until_ts and ts and ts > until_ts:
            continue
        if head7 and head7 not in body and head_ts and ts \
                and ts < head_ts:
            continue
        return c
    return None


def _rework_submitted(ref_rows, comments, author, prev_ts, until_ts):
    """两次打回之间是否有返工交件信号（ops#401 计轮门）：作者
    请复审帖，或返工行在该窗口内 done（updated 落窗口）。两者
    皆无＝后一次打回审的是在途新头，属流程账不计轮。"""
    if _author_rereview_request(comments, author, since_ts=prev_ts,
                                until_ts=until_ts):
        return True
    for r in ref_rows:
        if (r["owner"] == author and r["state"] == "done"
                and "[返工]" in (r.get("title") or "")
                and prev_ts and until_ts
                and prev_ts < (r.get("updated") or 0) <= until_ts):
            return True
    return False


def _rounds_skip_set(ref_rows):
    """链上已判不计轮的 verdict 来源键集（meta.rounds_skip，
    ops#401）：在途新头打回判不计轮时落痕，返工行后来 done
    也不回头重计。"""
    out = set()
    for r in ref_rows:
        meta = teamlib.parse_meta(r.get("meta", ""))
        out.update(t.strip() for t in
                   (meta.get("rounds_skip") or "").split(",")
                   if t.strip())
    return out


def _pool_review_covers_head(row, head7, head_ts, verdict_ts):
    """未认领池审查行是否已覆盖 PR 当前头（板行 2671）：meta.head
    指当前头、标题带当前头 sha7，或标题带「复审」且行更新不早于
    新头推送（未带 sha 的手工复审行惯例）。覆盖当前头的池行就是
    现行审查义务载体——作者返工交件后手工落池请复审（活例
    muse-pings#121 板行 2658/2670），文员不得把它当被取代行销掉：
    derive 档替代复审行被抑制不落板，销池行即孤儿销行、PR 无在
    审行。旧头池行（标题指旧头、更新早于新头）不算覆盖。"""
    if (row.get("owner") != "pool" or row.get("state") != "ready"
            or not teamlib.is_review_row(row)):
        return False
    if teamlib.parse_meta(row.get("meta", "")).get("head") == head7:
        return True
    title = row.get("title") or ""
    if head7 and head7 in title:
        return True
    since = head_ts or verdict_ts
    return bool(since and "复审" in title
                and (row.get("updated") or 0) >= since)


def _rounds_carrier(ref_rows):
    """PR 链轮次计数承载行：live 行优先，其次全部行；同组取
    rounds 最大、id 最大者（最新链位）。无行返回 None。"""
    if not ref_rows:
        return None
    live = [r for r in ref_rows if r["state"] != "done"]
    pool = live or ref_rows
    return max(pool, key=lambda r: (bookkeep.rounds_of(r), r["id"]))


def _xrepo_round_cmds(comments, author, members, parties):
    """PR 评论 -> 有效 /round 计轮事件列表（时刻升序）。有效＝
    行首 /round 异议往返|改派重开、署名是现算成员且为当事人
    （作者或当前审查链审查人）、授权门同 _xrepo_verdicts。
    打回不走 /round（/verdict changes 自动计，防双计）。"""
    out = []
    for c in comments or []:
        rest = find_command(c.get("body") or "", "/round")
        if rest is None:
            continue
        event = next((e for e in ("异议往返", "改派重开")
                      if rest.startswith(e)), None)
        if event is None:
            continue
        signer = parse_signer(c.get("body") or "")
        if not signer or signer not in members:
            continue
        if parties and signer not in parties:
            continue
        assoc = c.get("author_association")
        if assoc and assoc not in ALLOWED_ASSOC:
            continue
        out.append({"event": event, "signer": signer,
                    "cid": c.get("id"),
                    "ts": _iso_epoch(c.get("created_at"))})
    out.sort(key=lambda v: (v["ts"] or 0, v["cid"] or 0))
    return out


def _clerk_review_src_pr(src, repo):
    """文员自造审查行 src -> PR 号（板行 1713 对账收尾③扩围）：
    事件路点名行 pr-<号>（本仓，ref 复核把关）、对账池行
    xrepo-pr-<仓>-<号>、复审行 xrepo-rereview-<仓>-<号>-c<评论>-<头7>。
    其余 src（人工行、pr-<号>:machine-line 等）返回 None 不碰。"""
    # pr-<号> 只认本仓（事件路只达 muse-pings，src 不带仓名，
    # 他仓同号 PR 关闭不得误销）；xrepo-* src 自带仓名。
    m = ((re.fullmatch(r"pr-(\d+)", src or "")
          if repo == "muse-pings" else None)
         or re.fullmatch(rf"xrepo-pr-{re.escape(repo)}-(\d+)", src or "")
         or re.fullmatch(
             rf"xrepo-rereview-{re.escape(repo)}-(\d+)-c\d+-[0-9a-f]+",
             src or ""))
    return int(m.group(1)) if m else None


def _clerk_esc_src_pr(src, repo):
    """审催行 src=clerk-review-esc-<仓>-<号> -> PR 号，其余 None。"""
    m = re.fullmatch(rf"clerk-review-esc-{re.escape(repo)}-(\d+)",
                     src or "")
    return int(m.group(1)) if m else None


def _is_clerk_auto_review_src(src):
    """文员自造一审行 src：跨仓对账池行 xrepo-pr-<仓>-<号>／本仓
    事件路点名行 pr-<号>。手工行 src 为空或人名，不在此列。"""
    return bool(re.fullmatch(r"xrepo-pr-.+-\d+", src or "")
                or re.fullmatch(r"pr-\d+", src or ""))


# ---------- ops#84 B：muse-ops 开放 Issue 无板行检出 ----------

# 扫描类判据定义在 rules.scans（体量拆分），此处转发保持
# 判据单点导入面不变。
from .scans import (  # noqa: E402,F401
    origin_missing, _iso_epoch, _escalation_clean, _escalation_hit, _escalation_self_closure, _escalation_covered, user_mention_targets, _close_facts, _proposal_records, parse_handoff, _pr_closed_now, parse_done_human, done_human_authorized, user_mention_item, parse_acceptor_name, src_issue_number, OPS_ISSUE_COVERAGE_T0, ORIGIN_CHECK_T0, ORIGIN_CHECK_GRACE_SEC, ORIGIN_DERIVED_RE, _ORIGIN_VALUE_RE, _WO_HEAD_RE, COMMENT_ESCALATION_T0, _ESCALATION_RE, _ESCALATION_DONE_RE, _ESCALATION_NEG_RE, _ESCALATION_QUOTED_RE, _ESCALATION_STRONG_RE, _ESCALATION_DESCRIPTIVE_RE, _NEG_PREFIX, _LANDED_ROW_RE, _ESCALATION_CLOSURE_RE, _ESCALATION_NEW_MATTER_RE, _CITED_ROW_RE, USER_MENTION_T0, _USER_MENTION_RE, _AGENT_SIGNER_RE, _MACHINE_POST_MARKS, _B_PROPOSAL_MARKER_RE,
)
