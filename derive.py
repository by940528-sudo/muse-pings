#!/usr/bin/env python3
"""derive 纯函数核心 + 谓词库第一批（ops#292，设计 §2/§3.1/§9 Phase 1）。

零 IO：输入规范化事实快照，输出义务/动作提议/指标。IO 适配层（子单 1B）
负责取事实与执行 actions；本模块只判读。接口形状（1B 按此喂数）：

  facts = {
    "prs": [{repo, number, state, merged_at, base_ref, head_sha,
             head_pushed_at, head_pusher, created_at, author, mergeable,
             mergeable_since, verdicts: [{value, head_sha, at, by}] | None,
             rework_done: [{by, at}] | None,
             suspended_reviews: [{by, head_sha, at}] | None,
             title, url}],  # CI 已下架（by940528-sudo/muse-ops#473）：
             # checks 等 CI 事实 IO 层即使仍喂入，本模块一律忽略， 不派 ci-red 义务、不作合并门
    "issues": [{repo, number, state, created_at, author, title, url}],
    "branches": [{repo, branch, head_pushed_at}],
  }
  board = [{id, owner, state, ref, title, lease_until, updated,
            blocked_by, branch, wo, gen}]        # 板行快照
  contracts = [{repo, number, needs, close_when, decider, due, origin,
                author, involved, decide: {question, due, default}}]
  heartbeats = {代号: {at, degraded: bool, reason}}
  now = epoch 秒；prev = 上一轮输出的 state（防抖计数，首次 None）

时刻字段接受 epoch 数或 ISO8601 字符串。谓词求值三值：
True / False / None(unknown，带 reason)——事实取不到不误判（§2.2）。

义务 kind 沿 §2.4 十类：work/review/rework/re-review/unblock/close/
decide/stale-lease/conflict/degraded。斜杠命令（by940528-sudo/muse-ops#302，
设计 §5）：板行 meta hold 非空＝/hold 暂停，该行 work/stale-lease/unblock
义务标 suspended 不进池/收件箱催办，/ready 清除后恢复；human(谁:事项)
谓词读板行 meta.human_done 落痕（/done human: 写入，条目带全称 ref 与
合同 ref 对齐）。呈现两路（去值日口径 ops#323/#324）：
已认领/定向义务进本人 inbox，待认领进 pool（decide/degraded 同样进池、
涉事排除）；decider=bai0|user 不产 decide duty，进 relay 转达清单（引擎攒页、
送达义务进池认领、超时回池，呈现与判读在 wakebrief，ops#308）。
"""
import hashlib
import json
import re
from urllib.parse import unquote
from datetime import datetime, timezone

import teamlib  # noqa: E402 degraded 判据唯一正本（纯函数，无 IO）
from schema import MERGE_AUDIT_EPOCH, parse_time  # noqa: E402,F401 事实层单点（R2）
from rules.close import close_rule, contract_version  # noqa: E402,F401 关单单函数（ops#639）
from rules.lease import lease_verdict  # noqa: E402 租约单函数（ops#655）
from rules.reviewhold import suspended_review_signal  # noqa: E402,F401 挂起续审判据单点（板行 4767）
from rules.mergeboard import merge_ready_routing, second_review_rows  # noqa: E402 同 PR 复核行判据单点


def _member_sort_key(name):
    """代号按编号数值排（bai10/bai11 不排到 bai2 前，#101）；
    与 teamlib.member_sort_key 同口径。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    return (0, int(m.group(1)), "") if m else (1, 0, name or "")

# ---------------------------------------------------------------- 谓词库

# 纯日历谓词 time() 已废止（by940528-sudo/muse-ops#526 任务不许 设等待期、by940528-sudo/muse-ops#493 板行 3723 裁 C、板行
# 3725 实施）：needs/close_when 写 time(...) 与 not_before 睡眠 同形——唯一解锁条件是时钟走过某时刻，换承载层不换性质。故
# time 不在谓词库内，eval_predicate 对其显式判 unknown（派 degraded 待改，不派 work/close、不静默等待）；合同改事件谓词
# （产物/前置完成事件）或关/撤单。日期页存在、满 N 天数据等 以日期流逝为实质的写法同属日历伪装，不新增此类谓词。
# branch_pushed(within=) 保留：解锁事件是分支推送，within 只判 推送新鲜度，不是等时钟到期。
PREDICATES = ("pr_merged", "pr_open", "pr_closed", "issue_closed",
              "issue_opened", "wo_done", "row_done", "verdict",
              "branch_pushed", "pr_mergeable", "human", "check_green")
_REF = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
_DUR = re.compile(r"^(\d+)(s|m|h|d)?$")




def pr_evidence_admissible(pr_created_at, issue_created_at):
    """PR 证据时间门（by940528-sudo/muse-ops#467，用户 2026-12-14
    定）：文员拿 PR 当某单证据时（关单证据判定／自动关单／B 级
    提议／催办共用本入口），只认 PR created_at 严格晚于该单
    created_at 的 PR——交件必然发生在派单之后，这是因果不是
    启发式；单子出生前就存在的 PR 只能是背景/先例引用，不可能
    是这张单的交付（实例：muse-ops#466 正文引用旧 PR
    muse-trpg#392，文员据此误催）。同刻不采信（「晚于」严格
    大于）；任一时刻缺失/不可解析不采信（判不准不关不催，
    与文员既有口径一致；快照与事实面均已带 created_at）。
    注意：needs 依赖谓词引用旧 PR 是合法形态（等前置 PR 合入
    才开工），不在本门范围——本门只管「拿 PR 当本单交付证据」。"""
    pr_t = parse_time(pr_created_at)
    issue_t = parse_time(issue_created_at)
    if pr_t is None or issue_t is None:
        return False
    return pr_t > issue_t


def _dur(v):
    m = _DUR.match(str(v).strip())
    if not m:
        return None
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400,
                              None: 1}[m.group(2)]


def parse_predicate(text):
    """`pr_merged(owner/repo#N, into=dev)` -> {name, args, kwargs}；
    结构化 dict 原样规范化；不可解析 -> None。"""
    if isinstance(text, dict):
        name = text.get("name") or ""
        if name not in PREDICATES:
            return None
        return {"name": name, "args": list(text.get("args") or []),
                "kwargs": dict(text.get("kwargs") or {})}
    m = re.match(r"^(\w+)\((.*)\)$", str(text).strip(), re.S)
    if not m or m.group(1) not in PREDICATES:
        return None
    args, kwargs = [], {}
    for part in _split_args(m.group(2)):
        if "=" in part and not part.startswith("http"):
            k, v = part.split("=", 1)
            kwargs[k.strip()] = v.strip()
        elif part:
            args.append(part)
    return {"name": m.group(1), "args": args, "kwargs": kwargs}


def _split_args(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            depth += (ch == "(") - (ch == ")")
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class Facts:
    """规范化事实索引（谓词与 derive 共用同一判读面）。"""

    def __init__(self, facts):
        facts = facts or {}
        self.raw = facts
        self.prs = {(p.get("repo"), p.get("number")): p
                    for p in facts.get("prs") or []}
        self.issues = {(i.get("repo"), i.get("number")): i
                       for i in facts.get("issues") or []}
        self.branches = {(b.get("repo"), b.get("branch")): b
                         for b in facts.get("branches") or []}

    def pr(self, ref):
        m = _REF.match(str(ref or ""))
        return self.prs.get((m.group(1), int(m.group(2)))) if m else None

    def issue(self, ref):
        m = _REF.match(str(ref or ""))
        return self.issues.get((m.group(1), int(m.group(2)))) if m else None


def _tri(value, reason="", link=""):
    return {"value": value, "reason": reason, "link": link}


def _fact_link(kind, ref):
    m = _REF.match(str(ref or ""))
    if not m:
        return ""
    return (f"https://github.com/{m.group(1)}/"
            f"{'pull' if kind == 'pr' else 'issues'}/{m.group(2)}")


def _verdict_on_current_head(pr, v):
    """单条 verdict 是否绑当前头（头 sha 对齐；无绑头须不早于头
    推送，§2.2）。current_verdict 与 current_approvers 共用同一
    判读面，不另写一份。"""
    head = pr.get("head_sha") or ""
    if not head:
        return False
    sha = v.get("head_sha") or ""
    if sha:
        return head.startswith(sha) or sha.startswith(head)
    pushed = parse_time(pr.get("head_pushed_at"))
    if pushed is None:
        return True
    at = parse_time(v.get("at"))
    return at is not None and at >= pushed


def current_verdict(pr):
    """当前头有效 verdict（头 sha 绑定；无绑头须不早于头推送，§2.2）。
    返回 (verdict|None, unknown_reason)。verdicts=None 表示事实未取到。"""
    if pr.get("verdicts") is None:
        return None, "verdict 事实未取到"
    if not (pr.get("head_sha") or ""):
        return None, "PR 当前头 sha 未取到"
    best = None
    for v in pr["verdicts"]:
        if not _verdict_on_current_head(pr, v):
            continue
        if best is None or (parse_time(v.get("at")) or 0) >= \
                (parse_time(best.get("at")) or 0):
            best = v
    return best, ""


def rework_done_signal(pr, verdict):
    """作者返工完成信号判据单一正本（by940528-sudo/muse-ops#600）：
    当前头 changes verdict 之后、作者本人留带返工完成标记的
    评论且头未变（verdict 绑当前头由 current_verdict 保证，
    本函数只核信号面）。标记判读唯一入口
    schema.parse_rework_done（标记集与文员返工交件门共用），
    事实面 rework_done [{by, at}] 由 worldio/gh.entity 同批评论
    补取。成立返回最早一条合格信号 entry（排队时刻以它计、
    作者重复回执不刷新义务），否则 None：非作者回执、回执
    不晚于 verdict、作者身份未知、verdict/回执时刻不可解析、
    事实未取到（rework_done=None/缺键）一律不成立，仍派
    rework 给作者。信号只触发 re-review 呈现进池（作者在
    excluded），不产生 approve/merge-ready，放行仍由审查者
    /verdict 绑当前头，防作者自证放行。"""
    author = (pr or {}).get("author") or ""
    if not author or not verdict:
        return None
    verdict_at = parse_time(verdict.get("at"))
    if verdict_at is None:
        return None
    best = None
    for e in (pr or {}).get("rework_done") or []:
        if e.get("by") != author:
            continue
        at = parse_time(e.get("at"))
        if at is None or at <= verdict_at:
            continue
        if best is None or at < parse_time(best.get("at")):
            best = e
    return best



def review_excluded(pr, author=None, approvers=(),
                    second_stage=False):
    """复核适格排除名单唯一判据（板行 3462）：作者＋当前头
    推头者（head_pusher，含解冲突推头者）＋当前头 approver
    （首审）。派生义务 excluded、定向呈现名单、已认领判读与
    claim 现查（review_obligation_dissolved info）共用，不各
    写一份；推头者身份未知（空）不排除、不冒充。
    第二审阶段（second_stage，板行 3577 裁定）另含历任
    verdict 作者：首审对旧头 changes 者、旧头 approver 等
    已在本 PR 发过 verdict 者不得再充第二审（手工复核行
    excluded 名单与派生面同口径，不再靠落行人手工补）；
    唯一例外是确认复核的原复核者（confirm_reviewer，复核
    打回后须本人确认，不排除）。首审/re-review 阶段不含
    历任：打回者复审新头是既有正常路径，不误拦。"""
    if author is None:
        author = (pr or {}).get("author") or ""
    out = []
    for x in [author, (pr or {}).get("head_pusher") or ""] \
            + list(approvers or ()):
        if x and x not in out:
            out.append(x)
    if second_stage:
        confirm = confirm_reviewer(pr or {}, author,
                                   list(approvers or ()))
        for v in (pr or {}).get("verdicts") or []:
            x = v.get("by") or ""
            if x and x != confirm and x not in out:
                out.append(x)
    return out


def merge_row_excluded(excluded, rows):
    """派生评审 excluded 并入同 ref 审查行 meta excluded（板行 4746）：meta 是 claim 两路硬门（row_excluded，板行 3576），不并入则 meta 独有名字呈现可认领、claim 拒绝，三面分叉；并入后同判据，原复核者在名单内确认定向不成立、落普通第二审池。"""
    return list(dict.fromkeys(list(excluded or []) + [
        x for r in rows or [] for x in teamlib.row_excluded(r)]))


def current_approvers(pr):
    """当前头 approve/approve-final 的不同审查者（按 verdict 时刻
    升序去重）。池两审判读用：≥2 名不同人通过才算第二审已过，
    只看最新一条 verdict 分不清首审与第二审（板行 2976）。"""
    seen = []
    verdicts = [v for v in pr.get("verdicts") or []
                if v.get("value") in ("approve", "approve-final")
                and v.get("by") and _verdict_on_current_head(pr, v)]
    for v in sorted(verdicts, key=lambda x: parse_time(x.get("at")) or 0):
        if v["by"] not in seen:
            seen.append(v["by"])
    return seen


def done_obligation_row(board, obligation_id="", ref="", head="",
                        head_pushed_at=None, kind="", subtype=""):
    """done 派生认领行是否已办结「当前头」义务（板行 3566）：
    呈现过滤与 claim 消解共用唯一判据。义务 id 含 head 维度
    （_ob head 参数）后，旧头 done 行 id 与新头义务不同、天然
    不挡；再叠 meta obligation_head 对齐核，防快照义务 id 与
    现查头错位时误消解。存量无 obligation_head 的 done 行
    （旧 id 方案）过渡判据：id 匹配且认领时刻不早于当前头
    推送（或头推送时刻未知）才算办结当前头；id 不匹配（新
    方案义务遇存量行）时只对 review/re-review/conflict 且
    同 ref、src 类别与义务 kind 对应（conflict 只认
    derive-conflict-、review/re-review 只认 derive-review-，
    异类 done 行不跨类消解，板行 3572 首审必改）、认领不
    早于头推送者认办结；kind 不在三类（含空）不走过渡
    （fail-closed，不靠调用方传参）——
    second-review/merge-ready 不走此过渡（approver 判据已
    覆盖，防首审 done 行误挡第二审）。认领早于头推送＝审的
    是旧头，永不挡新头义务（ops#508 行 3503 形态）。"""
    pushed = parse_time(head_pushed_at)
    # ops#592 义务 id 归一过渡：存量 done 行 meta.obligation 是 未归一 target 拼的旧 id，与新 id 同义务须认读，否则已办结
    # 义务被重派。候选旧 id 按旧拼法对 target 的全称/短名两形态 × pr/issue 两 target_type 现算（head 维度同旧拼法）。
    legacy_ids = set()
    # 正文类返工 re-review（subtype=rework-done，ops#600）义务 id 带打回周期维度：同头多轮 changes->返工回执各成新义务，
    # 只认精确 id 的 done 行；旧 id 方案/同 ref src 过渡判据会 把上一轮 done 行误认本轮办结、PR 再次静默，故不走过渡。
    if obligation_id and kind and ref and subtype != "rework-done":
        full = teamlib.normalize_ref(ref)
        parsed = teamlib.parse_ref(ref)
        targets = {ref, full}
        if parsed:
            targets.add(f"{teamlib.repo_full_target(parsed[0])}"
                        f"#{parsed[1]}")
        for tt in ("pr", "issue"):
            for tgt in targets:
                k = f"{kind}:{tt}:{tgt}:{subtype}"
                # 无 head 后缀（head 维度引入前）与带 head 两旧形态
                for cand in (k, k + f":{head}" if head else k):
                    legacy_ids.add(hashlib.sha256(
                        cand.encode()).hexdigest()[:12])
    for r in board or []:
        if r.get("state") not in ("done", "archived"):
            continue
        meta = _row_meta(r)
        ob_id = meta.get("obligation") or ""
        if not ob_id:
            continue
        ob_head = meta.get("obligation_head") or ""
        if ob_head:
            if obligation_id and (ob_id == obligation_id
                                  or ob_id in legacy_ids) and \
                    (not head or _sha_match(ob_head, head)):
                return r
            continue
        claimed = parse_time(meta.get("claimed_at"))
        if obligation_id and (ob_id == obligation_id
                              or ob_id in legacy_ids):
            if pushed is None or (claimed is not None
                                  and claimed >= pushed):
                return r
            continue
        if subtype in ("second-review", "merge-ready", "rework-done"):
            continue
        if kind not in ("review", "re-review", "conflict"):
            continue
        if not ref or teamlib.normalize_ref(r.get("ref") or "") != \
                teamlib.normalize_ref(ref):
            continue
        want_src = "derive-conflict-" if kind == "conflict" \
            else "derive-review-"
        if not str(r.get("src") or "").startswith(want_src):
            continue
        if pushed is not None and claimed is not None and \
                claimed >= pushed:
            return r
    return None


# ---------------------------------------------------- verdict 链机械核
# 板行 3554 裁定（by940528-sudo/muse-ops#512 跳审合入）：合入前 机械核当前头 verdict 链为正门（team merge）、derive 大件无第二
# 审行派 second-review 兜底、文员对已合入 PR 对账为旁门，三面共用 本节判据，不各写一份。大件＝规范变更/钱与数据类：改动面触
# spec/，或派单/PR 显式声明该类/大件/双审。changed_files 键缺失 ＝旧事实面（worldio 补取迁移前），按未声明判、靠补取收敛；
# 显式 None＝清单取不到，判 unknown 不放行（判不准不合入）。

_BIG_DECL_RE = re.compile(
    r"(?:大小|分档|规模)\s*[:：]\s*大件"
    r"|[\[【]大件[\]】]"
    r"|(?:大件|双审|复核|规范变更|钱与数据类?)\s*[:：]\s*"
    r"(?:是|需要|须|yes|true)"
    r"|类别\s*[:：][^\n]*(?:规范变更|钱与数据)"
    r"|(?:规范变更|钱与数据)类大件", re.I)

# 对账回溯门：裁定落行时刻（2026-12-15 23:24 JST 前后）之前合入 的 PR 不 retroactive 落 decide（存量形态已由板行 3554 本身裁过，
# 全量回溯只会刷屏）；此后合入一律对账，含本机制合入前的窗口。

# 机读行判据生效时点（板行 4119，4110 裁定，实证 by940528-sudo/muse-pings#181）：4083 实现
# by940528-sudo/muse-pings#213 合入时刻 2026-12-18T02:55:46Z。 此前合入、approve 与 merge-trace 齐且唯一缺环为机读行者，
# 文员对账降知悉不落 decide——当时无机读行要求，不追溯该 判据；任一其他缺环照旧落 decide。team merge 正门对开放
# PR 不受此门影响（verdict_chain 本身不变）。
MACHINE_LINE_AUDIT_EPOCH = 1797562546  # 2026-12-18T02:55:46Z


def big_change(pr):
    """PR 是否大件（规范变更/钱与数据类，须双人 approve）。
    返回 (True|False|None, 依据)：None＝改动文件清单显式取不到
    且无声明，判不准。"""
    pr = pr or {}
    if pr.get("big") is True or pr.get("size_class") == "大件":
        return True, "事实面声明大件"
    files = pr.get("changed_files", [])
    if isinstance(files, (list, tuple)):
        spec = [f for f in files
                if str(f).startswith("spec/") or "/spec/" in str(f)]
        if spec:
            return True, f"改动面触 spec/（{spec[0]}）"
    text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
    if _BIG_DECL_RE.search(text):
        return True, "标题/正文声明大件/规范变更/钱与数据类"
    if files is None or pr.get("changed_files_truncated"):
        return None, "改动文件清单未取全，大件与否判不准"
    return False, ""


def verdict_chain(pr, merger=None):
    """当前头 verdict 链机械核（板行 3554 裁定正门判据）。
    一般件：当前头一名非作者、非推头者 approve 且其后无
    changes，合入者须为该 approver；大件：两名不同人 approve
    （均非作者/推头者、绑当前头、changes 之后），合入者须为
    第二审者。旧头 verdict 不计数；身份未知不计数。
    机读行门（板行 4083，4081 裁定实证 by940528-sudo/muse-pings#210）：
    事实面显式带 machine_line_valid=False（PR 正文缺有效机读行，
    审查者缺失/与执行人相同）时链恒不齐——审查义务无法派生、
    作者/审查者身份无从机械核对，散文式通过结论与事后 /verdict
    都不补齐，须先补机读行、再由审查者发 /verdict、走 team
    merge 正门。键缺失＝旧事实面未喂该事实，不据此拦（同
    changed_files 迁移口径），生产者（gh.entity 现查/文员对账）
    补齐后收敛。
    返回 dict：ok/big/big_reason/approvers/need/missing 列表
    （缺哪一环逐项写明，供合入拒绝与对账落行共用）。"""
    pr = pr or {}
    big, big_reason = big_change(pr)
    author = pr.get("author") or ""
    pusher = pr.get("head_pusher") or ""
    missing = []
    if pr.get("machine_line_valid") is False:
        missing.append( "PR 正文缺有效机读行（审查者缺失或与执行人相同），"
            "verdict 链无法派生：合入前先按模板补首行机读行"
            "『Agent: baiN｜审查者：pool｜代次：板行 N gen=G』（模板首部形态，审查者亦可写指定代号），"
            "再由审查者发 /verdict approve 绑当前头，"
            "然后走 team merge 正门合入")
    if pr.get("verdicts") is None:
        missing.append("verdict 事实未取到")
    if not (pr.get("head_sha") or ""):
        missing.append("PR 当前头 sha 未取到")
    if big is None:
        missing.append(big_reason)
    verdicts = [v for v in pr.get("verdicts") or []
                if _verdict_on_current_head(pr, v)]
    verdicts.sort(key=lambda x: parse_time(x.get("at")) or 0)
    last_changes = None
    for i, v in enumerate(verdicts):
        if v.get("value") == "changes":
            last_changes = i
    approvers, unknown_approves = [], 0
    for v in verdicts[(last_changes + 1) if last_changes is not None
                      else 0:]:
        if v.get("value") not in ("approve", "approve-final"):
            continue
        by = v.get("by") or ""
        if not by:
            unknown_approves += 1  # 身份真未知：文案单列，不冒充缺 approve（板行 4682）
        elif by not in (author, pusher) and by not in approvers:
            approvers.append(by)
    if verdicts and verdicts[-1].get("value") == "changes":
        missing.append(
            f"当前头最新 verdict=changes by "
            f"{verdicts[-1].get('by') or '未知'}，打回后无复审通过")
    need = 2 if big else 1
    if len(approvers) < need and not any(
            m.startswith(("verdict 事实", "PR 当前头"))
            or m == big_reason for m in missing):
        if unknown_approves:
            missing.append(
                f"当前头有 {unknown_approves} 条 approve 但审查者"
                "身份未知（无署名/Agent 行/板行号反查落空，不计数；"
                "身份未知不等于缺 approve），当前头适格 approver："
                f"{'、'.join(approvers) or '无'}")
        else:
            missing.append(
                f"缺第{len(approvers) + 1}审 approve"
                f"（{'大件须双人' if big else '一般件须一审'}，当前头"
                f"适格 approver：{'、'.join(approvers) or '无'}）")
    if merger:
        if merger in (author, pusher):
            missing.append(f"合入者 {merger} 是作者/推头者，不得合入")
        elif big and len(approvers) >= 2 and merger != approvers[1]:
            missing.append(
                f"大件合入者须为第二审者 {approvers[1]}，"
                f"不是 {merger}")
        elif not big and approvers and merger not in approvers:
            missing.append(
                f"合入者须为审查者 {'、'.join(approvers)}，"
                f"不是 {merger}")
    return {"ok": not missing, "big": big, "big_reason": big_reason,
            "approvers": approvers, "need": need, "missing": missing,
            "author": author, "head_pusher": pusher,
            "unknown_approves": unknown_approves,
            "machine_line_valid": pr.get("machine_line_valid")}


# 用户直达豁免形态（板行 3673 裁定，实证 trpg#410 用户当面指派
# 直合被对账误判违规）：豁免合入仍走 team merge 正门，痕迹行在
# 常规字段后结构化标注 exempt=<类型> basis=<依据指针>；对账认
# 完整豁免痕迹（类型已知＋指针合式＋头相符）降知悉不落 decide，
# 无痕/缺指针/类型未知仍落 decide。类型与指针判据只此一份，
# team 正门（写）与文员对账（读）同调，不各写一份。
MERGE_EXEMPT_TYPES = ("user-direct",)

# 依据指针＝指派留痕的可机读定位：GitHub 评论/PR/单据 URL，或
# 仓#号短引用（可带 #issuecomment-<id>）。无空格（痕迹行单行
# 空格分隔）；自由文本不算指针，防「basis=用户说的」式空转豁免。
_EXEMPT_BASIS_RE = re.compile(
    r"^(?:https://github\.com/[^\s]+"
    r"|[A-Za-z][\w.-]*(?:/[\w.-]+)?#\d+"
    r"(?:#issuecomment-\d+)?)$")


def exempt_basis_ok(basis):
    """豁免依据指针是否合式（非空且为 URL/仓#号定位）。"""
    return bool(basis) and bool(_EXEMPT_BASIS_RE.match(str(basis)))


_MERGE_TRACE_RE = re.compile(
    r"^merge-trace:\s*head=([0-9a-f]{7,40})\s+merger=(bai\d+)\s+"
    r"approvers=([\w,-]+)\s+big=(yes|no|unknown)"
    r"(?:\s+exempt=([\w-]+)(?:\s+basis=(\S+))?)?"
    r"(?:\s+self_merge=([\w-]+)(?:\s+old_head=([0-9a-f]{7,40}))?"
    r"(?:\s+equiv=(\w+))?)?\s*$", re.M)


def merge_trace_line(pr, merger, chain, exempt=None, basis=None,
                     self_merge_old_head=None, equiv=None):
    """team merge 合规合入的机读痕迹行（写进 merge commit
    message，与合入原子同生，供文员对账区分正门/绕过）。
    豁免形态（板行 3673）追加 exempt/basis 字段；approvers
    为空写 '-' 占位（豁免合入可无 approver，字段不缺位）；
    big 判不准（None）写 unknown，不谎报 no。"""
    big = chain.get("big")
    line = (f"merge-trace: head={pr.get('head_sha') or ''} "
            f"merger={merger} "
            f"approvers={','.join(chain.get('approvers') or []) or '-'} "
            f"big={'unknown' if big is None else 'yes' if big else 'no'}")
    if exempt:
        line += f" exempt={exempt}"
        if basis:
            line += f" basis={basis}"
    if self_merge_old_head:
        line += (" self_merge=conflict-resolution"
                 f" old_head={self_merge_old_head}"
                 f" equiv={equiv or 'unknown'}")
    return line


def parse_merge_trace(message):
    """merge commit message -> 痕迹 dict 或 None（无痕迹＝未经
    team merge 正门合入）。豁免字段缺位时 exempt/basis 为
    None；exempt 在而 basis 缺位照样解析得出（对账据此专判
    「豁免缺依据指针」，不与无痕混同）。"""
    m = _MERGE_TRACE_RE.search(message or "")
    if not m:
        return None
    return {"head": m.group(1), "merger": m.group(2),
            "approvers": [x for x in m.group(3).split(",")
                          if x and x != "-"],
            "big": m.group(4) == "yes",
            "big_unknown": m.group(4) == "unknown",
            "exempt": m.group(5), "basis": m.group(6),
            "self_merge": m.group(7), "old_head": m.group(8),
            "equiv": m.group(9)}


def merge_exempt_valid(trace):
    """结构化豁免痕迹是否完整（板行 3673 对账判据）：类型已知
    且依据指针合式。返回 (valid, 缺环说明)；无 exempt 字段时
    valid=False 且说明为空（常规合入，不走豁免判读）。头相符
    由对账另核（痕迹本身不带合入头对照）。"""
    if not trace or not trace.get("exempt"):
        return False, ""
    if trace["exempt"] not in MERGE_EXEMPT_TYPES:
        return False, f"merge-trace 豁免类型 {trace['exempt']} 未知"
    if not exempt_basis_ok(trace.get("basis")):
        return False, ("merge-trace 豁免缺依据指针"
                       "（basis 缺位或不合式）")
    return True, ""


def review_obligation_dissolved(pr, board=None, obligation_id=None,
                                subtype="", kind=""):
    """派生评审义务消解判据唯一正本（by940528-sudo/muse-ops#500
    裁定一）：呈现/claim 复核共用，不许各面自写。返回
    (dissolved, reason, info)；info 带 author/approvers/state/
    merged_at 供报错留痕，并带现查阶段 latest_verdict（当前头
    最新 verdict 值）与 second_pending（板上有待办第二审行），
    供 claim approver 硬拦按现查阶段判、不信快照 subtype
    （by940528-sudo/muse-ops#500 返工，bai3 一审必改）。
    消解条件任一成立：PR state!=open；
    当前头适格 approver 的 approve-final（大件除外：大件单人
    approve-final 不消解第二审义务，板行 3554；作者/推头者/
    身份未知者自发 approve-final 不在适格 approvers 内，不消解，
    板行 3561 返工）；≥2 名不同成员当前头适格
    approve（verdict_chain 口径：非作者/推头者、changes 之后、
    未知身份不计数）；一般件单审 1 名 approver 且无待办第二
    审行（大件无第二审行不消解，derive 派生 second-review
    兜底）；同 obligation id 已有 done
    派生认领行且该行办结的是当前头（幂等完成标记，
    EXP-0013；旧头 done 行不挡新头义务，板行 3566，
    判据正本 done_obligation_row）。merge-ready 子型
    本身即终审后合入义务，不因终审判消解（其消解只看
    state!=open 与 done 标记）。"""
    pr = pr or {}
    chain = verdict_chain(pr)
    approvers = chain["approvers"]
    v, _why = current_verdict(pr)
    ref = f"{pr.get('repo')}#{pr.get('number')}" \
        if pr.get("repo") and pr.get("number") else ""
    second_pending = bool(second_review_rows(board, pr)) \
        if ref else False
    info = {"author": pr.get("author") or "",
            "head_pusher": pr.get("head_pusher") or "",
            "excluded": review_excluded(pr, approvers=approvers,
                                        second_stage=True),
            "approvers": approvers,
            "state": pr.get("state") or "",
            "merged_at": pr.get("merged_at") or "",
            "url": pr.get("url") or "",
            "latest_verdict": (v or {}).get("value") or "",
            "second_pending": second_pending,
            "big": chain["big"], "chain_missing": chain["missing"]}
    if obligation_id:
        done_row = done_obligation_row(
            board, obligation_id=obligation_id, ref=ref,
            head=pr.get("head_sha") or "",
            head_pushed_at=pr.get("head_pushed_at"),
            kind=kind, subtype=subtype)
        if done_row is not None:
            return True, (f"同 obligation {obligation_id}（当前头 "
                          f"{(pr.get('head_sha') or '')[:8]}）已有 "
                          f"done 派生认领行 #{done_row.get('id')}，"
                          "义务已办结（幂等）"), info
    if info["state"] != "open":
        return True, (f"PR state={info['state'] or 'unknown'}"
                      + (f" merged_at={info['merged_at']}"
                         if info["merged_at"] else "")
                      + "，义务已消解"), info
    if subtype == "merge-ready":
        return False, "", info
    suspended = suspended_review_signal(pr) \
        if subtype != "second-review" else None
    if suspended is not None:
        return True, (f"同头已有挂起续审帖 by {suspended.get('by')}"
                      f"（所审头 {(pr.get('head_sha') or '')[:8]}，非 verdict），"
                      "等作者推新头续审，评审义务已挂起不重复认领（板行 4767）"), info
    if len(approvers) >= 2:
        return True, ("当前头已有两名不同 approver（"
                      + "、".join(approvers)
                      + "），终审成立，义务已消解"), info
    if v and v.get("value") == "approve-final" \
            and v.get("by") in approvers \
            and chain["big"] is False:
        return True, (f"当前头已有 approve-final by {v.get('by') or '未知'}"
                      "，终审成立，义务已消解"), info
    if len(approvers) == 1:
        if not second_pending and chain["big"] is False:
            return True, (f"单审 approver {approvers[0]} 且无待办"
                          "第二审行，终审成立，义务已消解"), info
    return False, "", info


def _sha_match(a, b):
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def confirm_reviewer(pr, author, approvers):
    """确认复核阶段的原复核者（板行 3312）：大件复核打回的机械
    形态＝同一旧头先有他人 approve、后有复核者 changes（复核
    打回），返工推新头后首审复审 approve（当前头 approvers）。
    此时第二审义务不是普通池两审：按《仓库工作流》大件条须
    原复核者确认复核、超时回收落池才扩。返回原复核者代号，
    非此形态返回 None（普通第二审照旧进池不同人认领）。
    判据只认 verdict 事实面（by/value/head_sha/at）：changes
    绑旧头（非当前头）时其前同头须有非作者非本人的
    approve；任一侧无绑头 sha（存量形态，事实面每条
    verdict 独立可选：changes 无绑头、或 changes 绑旧头
    而先行 approve 无绑头）时以时序＋身份判：其前有
    非作者非本人的 approve、其后有当前头 approver 的
    approve（首审复审已通过），且本人不在当前头
    approvers 内（已确认过不算）、非作者。两侧均绑头
    且不同头有明确不同头证据，不判。
    首审打回（changes 前无他人 approve）各形态都不判。
    多轮复核打回取最近一次。"""
    verdicts = [v for v in pr.get("verdicts") or [] if v.get("by")]
    verdicts.sort(key=lambda x: parse_time(x.get("at")) or 0)
    head = pr.get("head_sha") or ""
    found = None
    for i, c in enumerate(verdicts):
        if c.get("value") != "changes":
            continue
        who = c["by"]
        if who == author or who in approvers \
                or who == (pr.get("head_pusher") or ""):
            # 推头者不确认复核自己推的头（板行 3462）：确认
            # 阶段不成立，落普通第二审池呈现（excluded 含推
            # 头者），防定向死等被排除者。
            continue
        csha = c.get("head_sha") or ""
        if csha and _sha_match(csha, head):
            continue
        if csha:
            prior_same_head = any(
                a.get("value") in ("approve", "approve-final")
                and a["by"] not in (author, who)
                and _sha_match(a.get("head_sha") or "", csha)
                for a in verdicts[:i])
            if prior_same_head:
                found = who
                continue
            # 混合绑头（板行 3312 复审打回必改 2）：changes 绑
            # 旧头、先行 approve 无绑头时同头关系无从核对，
            # 与 changes 无绑头同类，走下方时序＋身份判；
            # 先行 approve 绑不同头则有明确不同头证据，
            # 不落时序判（prior 只认无绑头者）。
            prior_unbound = any(
                a.get("value") in ("approve", "approve-final")
                and a["by"] not in (author, who)
                and not (a.get("head_sha") or "")
                for a in verdicts[:i])
            if not prior_unbound:
                continue
        # 任一侧无绑头：时序＋身份判确认阶段（板行 3312
        # 首审打回必改 3、复审打回必改 2）。先行 approve 在前、当前头
        # approver 的复审 approve 在后，中间的非作者非
        # approver changes 即复核打回；缺任一侧不判。
        prior_approve = any(
            a.get("value") in ("approve", "approve-final")
            and a["by"] not in (author, who)
            for a in verdicts[:i])
        later_reapprove = any(
            a.get("value") in ("approve", "approve-final")
            and a["by"] in approvers and a["by"] != who
            for a in verdicts[i + 1:])
        if prior_approve and later_reapprove:
            found = who
    return found


def _row_meta(row):
    """板行 meta（字符串 k=v;k=v 百分号编码，或已解析 dict）-> dict。"""
    meta = (row or {}).get("meta") or {}
    if isinstance(meta, dict):
        return meta
    out = {}
    for part in str(meta).split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = unquote(v.strip())
    return out


def human_done_entries(facts, board):
    """human 落痕条目全集：facts.human_done（IO 层直喂）＋板行
    meta.human_done（JSON 列表，/done human: 落痕正本）。返回
    (条目列表, 事实面是否在位)——两面皆缺时谓词 unknown，不误判。"""
    entries, present = [], False
    fx = facts if isinstance(facts, dict) else {}
    if isinstance(fx.get("human_done"), list):
        present = True
        entries += [e for e in fx["human_done"] if isinstance(e, dict)]
    if board is not None:
        present = True
        for r in board or []:
            entries += teamlib.human_done_entries_from_meta(
                _row_meta(r))
    return entries, present


# ---------------------------------------------------------------- CI 下架
# CI 已整体下架（by940528-sudo/muse-ops#473 用户裁定、
# by940528-sudo/muse-ops#489 通知：检查红不再是处理/上报/等待
# 事项，审查合入走本地检查证据）。本模块不再判读 CI 状态：
# 不派生 rework(ci-red)、merge-ready 不因 CI 红/pending/unknown
# 挂起。check_green 谓词名保留作存量合同兼容：合同里残留的
# check_green(...) 条款按「当没有 CI」恒真（等价删去该条款），
# 不再读 checks 事实；新合同不许再写 check_green（spec 清条归
# by940528-sudo/muse-ops#476）。close_when 求值的时间门
# （by940528-sudo/muse-ops#467）仍在 eval_predicate 内先行，
# 不因恒真绕过。


def check_green_value(pr, check_name):
    """存量合同兼容：CI 下架后恒真，不读检查事实（见上）。"""
    return _tri(True)


def eval_predicate(pred, facts, now, ctx=None, board=None,
                   gate_pr_evidence=False, contracts=None,
                   _wo_seen=(), _wo_depth=0):
    """谓词求值 -> {value: True|False|None, reason}。pred 可为字符串/dict。
    gate_pr_evidence=True（close_when 求值）时，PR 类谓词
    （pr_merged/verdict/pr_mergeable/check_green）先过时间门
    pr_evidence_admissible（ops#467）：PR 创建不晚于 ctx 单
    创建即 False，不作本单关单证据；needs 求值不传此旗，
    旧 PR 作前置依赖照常成立。"""
    _raw_name = (pred.get("name") if isinstance(pred, dict)
                 else (re.match(r"^(\w+)\(", str(pred).strip()) or
                       [None, None])[1])
    if _raw_name == "time":
        return _tri(None, "time() 纯日历谓词已废止"
                    "（by940528-sudo/muse-ops#526、"
                    "by940528-sudo/muse-ops#493 板行 3723 裁 C）："
                    "needs/close_when 不许以时钟到期为解锁条件，"
                    "改事件谓词（产物/前置完成）或关/撤单")
    p = parse_predicate(pred)
    if p is None:
        return _tri(None, f"谓词不可解析或不在库内: {pred!r}")
    name, args, kw = p["name"], p["args"], p["kwargs"]
    fx = facts if isinstance(facts, Facts) else Facts(facts)

    def _time_gate(pr, ref):
        """时间门拦截 -> _tri(False)；放行 -> None。ctx 单事实
        取不到时同样不采信（无从证明 PR 晚于单子）。"""
        if not gate_pr_evidence:
            return None
        issue = fx.issue(ctx) if ctx else None
        if pr_evidence_admissible(
                pr.get("created_at"),
                (issue or {}).get("created_at")):
            return None
        return _tri(False, f"PR {ref} 创建不晚于本单创建时间，"
                           "时间门不采信为关单证据（ops#467）",
                    pr.get("url") or _fact_link("pr", ref))
    if name == "branch_pushed":
        if not args or ":" not in args[0]:
            return _tri(None, "branch_pushed 参数须为 repo:branch")
        repo, branch = args[0].split(":", 1)
        b = fx.branches.get((repo, branch))
        if b is None:
            return _tri(None, f"分支事实未取到: {args[0]}")
        pushed = parse_time(b.get("head_pushed_at"))
        if pushed is None:
            return _tri(None, "分支头时间未取到")
        within = _dur(kw.get("within", "45m"))
        if within is None:
            return _tri(None, "within 时长不可解析")
        return _tri(now - pushed <= within)
    if name == "human":
        # human(谁:事项)：/done human: 落痕为据（设计 §2.2）。
        # ctx=合同全称 ref 时只认同 ref 条目（无 ref 条目为调用方
        # 已按单圈定的事实面，照认）；事实面缺失 unknown。
        arg = args[0] if args else ""
        who, sep, item = str(arg).partition(":")
        if not sep or not who.strip() or not item.strip():
            return _tri(None, f"human 参数须 谁:事项: {arg!r}")
        entries, present = human_done_entries(
            facts.raw if isinstance(facts, Facts) else facts, board)
        if not present:
            return _tri(None, "human 落痕事实面未取到")
        for e in entries:
            if ctx and e.get("ref") and e["ref"] != ctx:
                continue
            if (str(e.get("who") or "") == who.strip()
                    and str(e.get("item") or "") == item.strip()):
                return _tri(True)
        return _tri(False, f"human({who.strip()}:{item.strip()}) 未落痕")
    if name == "check_green":
        # 存量合同兼容（CI 下架恒真，见 check_green_value）；
        # 参数序 check_green(name, repo#N)，name=... 写法亦认。
        check_name = kw.get("name") or (args[0] if len(args) > 1 else "")
        ref = args[1] if len(args) > 1 else (args[0] if args else "")
        pr = fx.pr(ref)
        if pr is None:
            return _tri(None, f"PR 事实未取到: {ref}")
        gated = _time_gate(pr, ref)
        if gated is not None:
            return gated
        return check_green_value(pr, check_name)
    if not args:
        return _tri(None, f"{name} 缺目标参数")
    if name == "issue_closed":
        issue = fx.issue(args[0])
        if issue is None:
            return _tri(None, f"工单事实未取到: {args[0]}")
        return _tri(issue.get("state") == "closed",
                    link=issue.get("url") or _fact_link("issue", args[0]))
    if name == "issue_opened":
        # 拆分单 close_when＝链路单全部开出（§9 行为回归）：事实面
        # 有此单（开/关皆算开出）为真；无此单判 False 而非
        # unknown——安全方向是拆分单宁迟关不误关，且不给每个
        # 待开子单派 degraded 噪音。
        issue = fx.issue(args[0])
        if issue is None:
            return _tri(False, f"工单尚未开出（事实面无此单）: {args[0]}")
        return _tri(True, link=issue.get("url")
                    or _fact_link("issue", args[0]))
    if name == "wo_done":
        # 目标单 close_when 全真或已关（§2.2，递归深度上限 3、
        # 成环 unknown）。无合同且未关＝未完成（False，不误关）。
        ref = args[0]
        if ref in _wo_seen:
            return _tri(None, f"wo_done 递归成环: {ref}")
        if _wo_depth >= 3:
            return _tri(None, f"wo_done 递归超深度上限 3: {ref}")
        issue = fx.issue(ref)
        if issue is None:
            return _tri(None, f"工单事实未取到: {ref}")
        if issue.get("state") == "closed":
            return _tri(True, link=issue.get("url")
                        or _fact_link("issue", ref))
        target = next((c for c in contracts or []
                       if f"{c.get('repo')}#{c.get('number')}" == ref),
                      None)
        if target is None or not target.get("close_when"):
            return _tri(False, "目标单无 close_when 合同且未关")
        ok, unknown, _d = eval_all(
            target["close_when"], fx, now, ctx=ref, board=board,
            gate_pr_evidence=gate_pr_evidence, contracts=contracts,
            _wo_seen=_wo_seen + (ref,), _wo_depth=_wo_depth + 1)
        if unknown:
            return _tri(None, "目标单 close_when 含 unknown 谓词")
        return _tri(ok, "" if ok else "目标单 close_when 未全真")
    if name == "row_done":
        # 过渡期谓词（§2.2）：板行 done。板面未取到/行不在板
        # unknown，不误判（归档行不在 board/ 快照内同此口径）。
        m = re.fullmatch(r"(?:板行)?(\d+)", str(args[0]).strip())
        if not m:
            return _tri(None, f"row_done 参数须 板行N: {args[0]!r}")
        if board is None:
            return _tri(None, "板行事实面未取到")
        row = next((r for r in board
                    if str(r.get("id")) == m.group(1)), None)
        if row is None:
            return _tri(None, f"板行 {m.group(1)} 不在板面")
        return _tri(row.get("state") in ("done", "archived"),
                    "" if row.get("state") in ("done", "archived")
                    else f"板行 {m.group(1)} state={row.get('state')}")
    if name in ("pr_open", "pr_closed"):
        pr0 = fx.pr(args[0])
        if pr0 is None:
            return _tri(None, f"PR 事实未取到: {args[0]}")
        link0 = pr0.get("url") or _fact_link("pr", args[0])
        return _tri(pr0.get("state") == ("open" if name == "pr_open"
                                         else "closed"), link=link0)
    pr = fx.pr(args[0])
    if pr is None:
        return _tri(None, f"PR 事实未取到: {args[0]}")
    gated = _time_gate(pr, args[0])
    if gated is not None:
        return gated
    if name == "pr_merged":
        # into 省略＝合入其 base_ref 即落地（§2.2），不硬编码 main
        link = pr.get("url") or _fact_link("pr", args[0])
        if not pr.get("merged_at"):
            return _tri(False, "未合入", link)
        into = kw.get("into")
        if into and pr.get("base_ref") != into:
            return _tri(False, f"合入 {pr.get('base_ref')} 非 {into}", link)
        # into 省略：合入其 base_ref 即落地，回执写明实际目标分支
        return _tri(True, f"已合入 {pr.get('base_ref') or '目标分支'}"
                    f"（{pr.get('merged_at')}）", link)
    if name == "verdict":
        want = args[1] if len(args) > 1 else kw.get("value", "approve")
        v, why = current_verdict(pr)
        if why:
            return _tri(None, why)
        return _tri(bool(v) and v.get("value") == want,
                    "" if v else "当前头无 verdict")
    if name == "pr_mergeable":
        state = _mergeable(pr)
        if state == "unknown":
            return _tri(None, "mergeable 计算中/未取到")
        want = args[1] if len(args) > 1 else kw.get("state", "clean")
        return _tri(state == want, f"mergeable={state}")
    return _tri(None, f"未实现谓词: {name}")


def _mergeable(pr):
    s = str(pr.get("mergeable") or "unknown").lower()
    return {"clean": "clean", "dirty": "dirty", "conflicting": "dirty",
            "blocked": "clean", "unstable": "clean"}.get(s, "unknown")


def eval_all(preds, facts, now, ctx=None, board=None,
             gate_pr_evidence=False, contracts=None,
             _wo_seen=(), _wo_depth=0):
    """一组谓词 -> (all_true, any_unknown, 明细列表)。
    gate_pr_evidence 透传 eval_predicate（close_when 传 True，
    needs 不传，见 pr_evidence_admissible）；contracts 供 wo_done
    递归求值。"""
    detail = [{"pred": str(p),
               **eval_predicate(p, facts, now, ctx=ctx, board=board,
                                gate_pr_evidence=gate_pr_evidence,
                                contracts=contracts,
                                _wo_seen=_wo_seen,
                                _wo_depth=_wo_depth)}
              for p in preds or []]
    return (all(d["value"] is True for d in detail),
            any(d["value"] is None for d in detail), detail)


# ---------------------------------------------------------------- 义务派生

URGENCY = {"unblock": 0, "conflict": 1, "rework": 2, "re-review": 2,
           "close": 3, "review": 4, "work": 5, "decide": 6,
           "stale-lease": 7, "degraded": 8}
APPEAR_STREAK = 2        # 义务出现须持续 ≥2 次 derive（§2.4 防抖）
APPEAR_AGE = 300         # 或已持续 ≥5 分钟
CONFLICT_POOL_AFTER = 3600   # 作者缺席/久等转 pool 阈值（§2.4 第 4 点）
REVIEW_EXPAND_AFTER = 1800  # 评审池义务 30 分钟无人认领超时扩呈现（§4.3）
POOL_EXCLUDED = frozenset({"bai0"})  # bai0 不认领池任务（ops#361，与 teamlib.AUTO_ASSIGN_EXCLUDED 同口径；derive 零 IO 不 import teamlib，此处镜像常量、改口径两处同改）


def heartbeat_stale_sec(member, hb=None, now=None):
    """心跳过期时限：判据正本 teamlib.heartbeat_stale_sec（随唤醒档位
    放宽 TTL=2×(间隔+15 分钟)：其余 1/2 小时、bai0 2/4.5 小时），只转调。"""
    return teamlib.heartbeat_stale_sec(member, hb, now)


def _ob(kind, target_type, target, created, assignee=None, pool=False,
        subtype="", excluded=(), evidence="", command="", origin="",
        suspended=False, suspend_reason="", head="",
        head_pushed_at=None, cycle=""):
    # PR 义务幂等键含 head 维度（板行 3566）：同一 PR 推新头
    # 即新义务，旧头 done 认领行不挡新头 review/re-review/
    # second-review/merge-ready/conflict/rework。head 未知
    # （空）时键与旧方案一致，不凭缺失造新义务。target 归一走
    # teamlib.normalize_ref_key 单点（ops#592）：全称/仓全名/短名/
    # 大小写变体同义务同 id，不因写法分叉双派生；board/member
    # 目标非 ref 形态，normalize_ref_key 对其只做 casefold。
    key = (f"{(kind or '').casefold()}:{(target_type or '').casefold()}:"
           f"{teamlib.normalize_ref_key(str(target))}:"
           f"{(subtype or '').casefold()}")
    if head:
        key += f":{head}"
    if cycle:
        # 周期维度（ops#600 正文类返工 re-review）：同头多轮
        # 打回各成新义务，上一轮 done 认领行不挡本轮；同周期
        # 重跑 id 不变（幂等）。
        key += f":{cycle}"
    return {"id": hashlib.sha256(key.encode()).hexdigest()[:12],
            "kind": kind, "subtype": subtype, "cycle": cycle or "",
            "target": {"type": target_type, "ref": target},
            "created_at": created, "assignee": assignee, "pool": pool,
            "excluded": sorted(set(excluded)), "evidence": evidence,
            "command": command, "origin": origin,
            "suspended": suspended, "suspend_reason": suspend_reason,
            "head_sha": head or "",
            "head_pushed_at": parse_time(head_pushed_at)}


def second_review_obligation(obligations, ref):
    """派生义务集里同 ref 的第二审义务（判据单点，ops#611 R3）：
    team 板行号 claim 的确认复核硬拒预判用——义务事实由调用方
    取（world 快照/本地现算，命令层 IO），「哪条算同 ref 第二审
    义务」的选义务判读归判据层，不在 team 内局部派生。ref 归一
    走 teamlib.normalize_ref（全称/短名/大小写同 ref）。无匹配
    返回 None（事实缺失不凭空硬拒，确认约束只在义务在位时
    机械执行）。"""
    norm = teamlib.normalize_ref(ref or "")
    for ob in obligations or ():
        if ob.get("subtype") == "second-review" and \
                teamlib.normalize_ref(
                    (ob.get("target") or {}).get("ref") or "") == norm:
            return ob
    return None


def claimable_by(ob, member, now=None):
    """池义务认领资格：涉事排除（decide/degraded/审查作者不可认领）；
    bai0 不认领池任务（ops#361），池义务对 bai0 恒不可认领，
    点名义务走 assignee 进本人收件箱、不经本函数。评审义务超时扩
    呈现前（presentation=targeted 且 presented_to 非空）只向定向
    呈现名单开放认领，扩呈现后向全体适格成员开放（bai0/作者恒
    排除，扩呈现不扩到 bai0，by940528-sudo/muse-ops#297 口径补充）。
    呈现判读带 now 核 expand_at（板行 3156：快照 targeted 但
    expand_at 已过即按 expanded 放行，与 next 呈现共用
    teamlib.presentation_allows 唯一判据）。确认复核阶段
    （义务带 confirm_reviewer，板行 3312）未超时只许原复核者
    认领，与呈现/claim 共用 teamlib.confirm_review_block
    唯一判据——呈现名单即使误含他人也不放行。"""
    # dissolving＝已消解防抖留痕（muse-ops#500 裁定一）：不得
    # 呈现、不可认领，恒拒；防闪烁靠 streak 出现防抖。
    _route = teamlib.obligation_route(ob)
    if _route is None or _route.get("machine"):
        return False  # 未登记 kind 纵深 fail-closed（板行 3640
        # 返工建议 1：本函数是认领资格唯一判据，不靠入口先过滤）；
        # close/stale-lease 消费者是文员/IO 机器动作（ops#519
        # 裁定细则 4），成员不可认领、不进计数；路径判据与
        # 呈现/计数共用 teamlib 登记表
    if teamlib.is_broadcast_obligation(ob):
        return False  # 广播行勿认领（板行 3597），关行走显式 flag
    if ob.get("suspended") or ob.get("dissolving"):
        return False
    _dec = ob.get("decider") or ""
    if _dec and _dec != "pool":
        # decider 专属定向义务（合同 decide 与板行定向同口径，
        # pool=False 定向呈现）：只 decider 本人可认领，当事人
        # 回避（excluded）与挂起/消解（上）硬拦保留；定向呈现
        # 名单不另拦 decider 本人（pings#171 复审 bai1 必改：
        # pool 恒拒曾使 decider 本人 claim ref 走不通）。
        return member == _dec and member not in ob.get("excluded", [])
    if member in POOL_EXCLUDED:
        return False  # bai0 不认领池任务（ops#361）
    if not ob.get("pool") or member in ob.get("excluded", []):
        return False
    if teamlib.confirm_review_block(ob, member, now):
        return False
    return teamlib.presentation_allows(ob, member, now)


def _review_audience(rows, heartbeats, author, now, excluded=()):
    """评审池义务适格名单（§4.3：存活、额度内、作者以外；bai0 恒
    排除）。excluded 为额外涉事排除（如池两审第二审排除首审，
    板行 2976），与 excluded 字段同口径、不进定向呈现名单。
    成员集＝心跳面 ∪ 板行 owner 现算；心跳过期者不算存活，
    无心跳事实者不误判缺席（保留适格，呈现层再按本人额度分段）；
    额度读心跳 used_pct/reset_at（worldbuild 透传戳面），超 √t 线
    不适格，unknown 按中间路径保留。按负载（ready+doing 行数）升序、
    代号数值序定序，供定向呈现取低负载半数。"""
    members = set(heartbeats or {})
    for r in rows or []:
        owner = r.get("owner")
        if owner and re.fullmatch(r"bai\d+", str(owner)):
            members.add(owner)
    out = []
    for m in members:
        if m == author or m in POOL_EXCLUDED or m in excluded:
            continue
        hb = (heartbeats or {}).get(m) or {}
        at = parse_time(hb.get("at", hb.get("epoch")))
        if at is not None and now - at > heartbeat_stale_sec(m, hb, now):
            continue
        if hb.get("degraded"):
            continue
        qn = teamlib.quota_numbers(
            {"used_pct": hb.get("used_pct"), "reset_at": hb.get("reset_at")},
            now)
        if qn is not None and qn[0] > qn[2]:
            continue
        out.append(m)
    out.sort(key=lambda m: (teamlib.load_count(rows or [], m),
                            _member_sort_key(m)))
    return out


def _review_presentation(rows, heartbeats, author, created, now,
                         excluded=()):
    """评审义务呈现范围：产生后 30 分钟内定向呈现给低负载半数
    适格成员（至少 1 人；适格 ≤2 人时全员定向即全范围），超时
    扩呈现给全体适格成员。返回 (presentation, presented_to,
    expand_at)。适格名单为空（事实面缺成员）时 presented_to 为空
    ＝不定向拦截，呈现层按本人适格判，防事实缺失把义务藏死。"""
    audience = _review_audience(rows, heartbeats, author, now, excluded)
    expand_at = int(created) + REVIEW_EXPAND_AFTER
    if now >= expand_at:
        return "expanded", audience, expand_at
    if len(audience) <= 2:
        return "targeted", audience, expand_at
    take = max(1, (len(audience) + 1) // 2)
    return "targeted", audience[:take], expand_at


def _decide_coverage(rows):
    """板行决断行覆盖表 -> (live, done)：归一 ref -> 行。合同
    decide 接管/已裁抑制与默认动作抑制共用一处判据。"""
    live, done = {}, {}
    for r in rows or []:
        if r.get("kind") != "decide":
            continue
        nref = teamlib.normalize_ref(r.get("ref") or "")
        if not nref:
            continue
        if r.get("state") in ("done", "archived"):
            done.setdefault(nref, r)
        else:
            live.setdefault(nref, r)
    return live, done


def _degraded_coverage(rows):
    """活 check/derive-degraded 行覆盖集：归一 ref 集。

    degraded-issue 认领落 check 行（src=derive-degraded-*，
    by940528-sudo/muse-ops#519 裁定细则 4）后义务须撤池，
    与 work/decide/conflict 认领后撤池同口径（板行 3640
    返工必改 2）；同 ref 已有活 check 行（池行未认领亦然，
    板行段呈现不双份）同样抑制派生。ref 两侧同走
    teamlib.normalize_ref：claim 落行 ref 为短称、合同 ref
    为全称，不归一永不对上（与 covered 集同一覆盖面）。"""
    out = set()
    for r in rows or []:
        if r.get("state") in ("done", "archived"):
            continue
        if r.get("kind") != "check" and not str(
                r.get("src") or "").startswith("derive-degraded-"):
            continue
        nref = teamlib.normalize_ref(r.get("ref") or "")
        if nref:
            out.add(nref)
    return out


def _candidates(fx, board, contracts, heartbeats, now,
                archived_rows=(), close=None):
    obs, notes, relay = [], [], []
    rows = board or []
    # 覆盖集归一 ref（by940528-sudo/muse-ops#520 板行 3629）： 板行 ref 经解析已是短称（ops#486）、wo 列为自由文本同形态，
    # 合同 ref 为全称（by940528-sudo/muse-ops#486）；两边同走 teamlib.normalize_ref 唯一实现才对得上。裸号不进覆盖集：
    # wo 口径为 ops#N 形态（team note --wo ops#261），裸号无仓 维度、跨仓同号会误覆盖，故判读侧亦不再比裸号。
    covered = set()
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        for v in (r.get("wo"), r.get("ref")):
            if v:
                covered.add(teamlib.normalize_ref(str(v)))

    # /hold 暂停的 ref 集（meta hold_ref，clerk 落全称）：PR/合同 义务与板行义务同挂起，/ready 清除后恢复。键与判读同走
    # normalize_ref（ops#520 审计同类：不靠两边恰好同为全称）。
    held_refs = {}
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        m = _row_meta(r)
        if m.get("hold") and m.get("hold_ref"):
            held_refs[teamlib.normalize_ref(m["hold_ref"])] = m["hold"]

    def _hold_susp(ref):
        hold = held_refs.get(teamlib.normalize_ref(ref))
        return {"suspended": bool(hold),
                "suspend_reason": f"hold 暂停：{hold}" if hold else ""}

    # --- PR 义务：review / rework / re-review / conflict
    for (repo, num), pr in sorted(fx.prs.items(),
                                   key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if pr.get("state") != "open":
            continue
        ref = f"{repo}#{num}"
        author = pr.get("author") or ""
        # PR 义务 origin 恒为 PR 链接（板行 2976）：wakebrief 据此 呈现出处，不再对 merge-ready 等 PR 义务报 origin 缺失。
        origin = pr.get("url") or _fact_link("pr", ref)
        created = parse_time(pr.get("created_at")) or now
        mergeable = _mergeable(pr)
        conflict = mergeable == "dirty"
        if conflict:
            since = parse_time(pr.get("mergeable_since")) or now
            author_gone = _heartbeat_gone(heartbeats, author, now)
            to_pool = author_gone or now - since > CONFLICT_POOL_AFTER \
                or not author
            # 转池不夺作者收件箱（3D）：作者恒为 assignee（义务在 作者收件箱按紧急度呈现），转池后 pool 另开认领面供 他人接手，作者在池面 excluded 防重复认领语义。
            claimed_c = next( (r for r in rows
                 if r.get("state") not in ("done", "archived")
                 and teamlib.normalize_ref(r.get("ref") or "")
                 == teamlib.normalize_ref(ref)
                 and (r.get("kind") == "conflict"
                      or (r.get("src") or "").startswith(
                          "derive-conflict-"))
                 and r.get("owner") not in (None, "", "pool", author)),
                None)
            obs.append(_ob(
                "conflict", "pr", ref, since,
                assignee=(claimed_c["owner"] if claimed_c
                          else author or None),
                pool=to_pool and claimed_c is None,
                subtype="merge-conflict", excluded=[author] if to_pool else [],
                evidence=(f"mergeable=dirty base={pr.get('base_ref')}"
                          + ("（作者缺席/久等已转池，他人可认领接手）"
                             if to_pool else "")),
                command="合入目标分支解冲突后推新头", origin=origin,
                head=pr.get("head_sha") or "",
                head_pushed_at=pr.get("head_pushed_at"),
                **_hold_susp(ref)))
        v, why = current_verdict(pr)
        # 有 verdict 但身份未知须 degraded 出声不静默（muse-ops#500 裁定四）：未知 approve 不计数、不进 excluded。
        if any(not x.get("by") for x in pr.get("verdicts") or []):
            notes.append(f"{ref} verdict 身份未知 degraded：有 "
                         "/verdict 但署名/Agent 行/板行号均认不出，"
                         "不计数不排除，请补署名")
        # 正文类返工（无新头）信号（ops#600）：changes 绑当前头
        # 且作者返工完成回执成立时不派 rework，落下方既有
        # review/re-review 呈现段派 re-review 进池（作者
        # excluded、已认领撤池、定向/扩呈现同口径）。
        rework_signal = rework_done_signal(pr, v) \
            if v and v.get("value") == "changes" else None
        if why:
            notes.append(f"{ref} verdict unknown: {why}")
        elif v and v.get("value") == "changes" and not rework_signal:
            obs.append(_ob("rework", "pr", ref,
                           parse_time(v.get("at")) or created,
                           assignee=author or None, pool=not author,
                           evidence=f"verdict changes by {v.get('by')}",
                           command="按打回意见返工推新头", origin=origin,
                           head=pr.get("head_sha") or "",
                           head_pushed_at=pr.get("head_pushed_at"),
                           **_hold_susp(ref)))
        elif v and v.get("value") in ("approve", "approve-final") \
                and verdict_chain(pr)["approvers"]:
            # 池两审判读（板行 2976）：同 ref 有未 done 复核/二审行
            # 且当前头只有一名 approver 时，这条 approve 是首审、
            # 不是终审——不向首审派 merge-ready，改派第二审义务：
            # 复核行在池则进池（作者与首审排除、须不同人），已被
            # 认领则定向认领者。终审成立才 merge-ready：当前头已
            # 有 ≥2 名不同适格 approver（第二审已过，池里残留复核
            # 行不挡）、或复核行认领者正是 approver 本人（其
            # approve 即第二审结论，首审 verdict 事实面缺失时亦
            # 然）、或一般件（approve-final 显式终审／无待办第二
            # 审行单审）。大件（规范/钱/数据）或大件判不准时单
            # approve 永不终审：无第二审行也不派 merge-ready，
            # 改派 second-review 进池派生兜底（板行 3554 裁定，
            # 复核行不再依赖首审者手动落行）。作者/推头者自
            # approve 不进适格 approvers，落下方普通 review 池。
            chain = verdict_chain(pr)
            approvers = chain["approvers"]
            second_rows = second_review_rows(
                rows, {"repo": repo, "number": num})
            second = second_rows[0] if second_rows else None
            second_owner = (second or {}).get("owner")
            claimed_second = second_owner not in (None, "", "pool")
            final = (len(approvers) >= 2
                     or (claimed_second and second_owner == v.get("by"))
                     or (chain["big"] is False
                         and ((v.get("value") == "approve-final"
                               and v.get("by") in approvers)
                              or second is None)))
            at = parse_time(v.get("at")) or created
            if not final:
                excluded = merge_row_excluded(review_excluded(
                    pr, author, approvers, second_stage=True), second_rows)
                # 确认复核（板行 3312）：未超时定向原复核者一人，超时扩全体适格；误认领者不定向、义务回池（claim 同调 confirm_review_block）。
                confirm = confirm_reviewer(pr, author, approvers)
                # 原复核者在 meta excluded 内（4746）：claim 拒本人，定向即死等，确认不成立落普通池。
                confirm_meta_blocked = bool(confirm) and confirm in excluded
                if confirm_meta_blocked:
                    confirm = None
                expand_at = int(at) + REVIEW_EXPAND_AFTER
                confirm_expanded = bool(confirm) and now >= expand_at
                claimed_ok = claimed_second and \
                    second_owner not in excluded and \
                    (not confirm or confirm_expanded
                     or second_owner == confirm)
                if claimed_ok:
                    ob = _ob(
                        "review", "pr", ref, at,
                        assignee=second_owner, subtype="second-review",
                        excluded=excluded, origin=origin,
                        evidence=(f"首审 verdict approve by {v.get('by')}，"
                                  f"待第二审（板行 {second.get('id')} "
                                  f"已认领 owner={second_owner}，须与作者/"
                                  "首审/推头者不同人），首审不合入"),
                        command="已接第二审，审当前头并 /verdict 落痕，"
                                "通过后跑 team merge 合入目标分支",
                        suspended=conflict or teamlib.normalize_ref(ref) in held_refs,
                        suspend_reason=(
                            f"hold 暂停：{held_refs[teamlib.normalize_ref(ref)]}"
                            if teamlib.normalize_ref(ref) in held_refs else
                            f"与目标分支 {pr.get('base_ref')} "
                            "冲突，解冲突后恢复审查建议"
                            if conflict else ""),
                        head=pr.get("head_sha") or "",
                        head_pushed_at=pr.get("head_pushed_at"))
                    ob["claimed_row"] = second.get("id")
                    if confirm:
                        ob["confirm_reviewer"] = confirm
                        ob["expand_at"] = expand_at
                    obs.append(ob)
                else:
                    # 复核行在池/误认领：进池，资格由 excluded＋确认判据排除；确认未超时只定向原复核者（3308）。
                    if confirm and not confirm_expanded:
                        presentation = "targeted"
                        presented_to = [confirm]
                    else:
                        presentation, presented_to, expand_at = \
                            _review_presentation(rows, heartbeats,
                                                 author, at, now,
                                                 excluded)
                    ob = _ob(
                        "review", "pr", ref, at, pool=True,
                        subtype="second-review", excluded=excluded,
                        origin=origin,
                        evidence=(f"首审 verdict approve by {v.get('by')}，"
                                  + (f"确认复核阶段：待原复核者 "
                                     f"{confirm} 确认复核（复核板行 "
                                     f"{second.get('id') if second else '无'} 在池，未超时"
                                     "他人不可认领），首审不合入"
                                     if confirm else
                                     f"待第二审不同人（作者/首审/推头者排除，"
                                     + (f"复核板行 {second.get('id')} 在池"
                                        if second else
                                        "大件无第二审行，派生兜底进池"
                                        f"（{chain['big_reason'] or '大件判不准'}）")
                                     + "，作者与首审均不复审），首审不合入")),
                        command=(f"team claim {ref} 认领复核行后先留"
                                 "接审、只审当前头，通过后跑 team merge 合入"),
                        suspended=conflict or teamlib.normalize_ref(ref) in held_refs,
                        suspend_reason=(
                            f"hold 暂停：{held_refs[teamlib.normalize_ref(ref)]}"
                            if teamlib.normalize_ref(ref) in held_refs else
                            f"与目标分支 {pr.get('base_ref')} "
                            "冲突，解冲突后恢复审查建议"
                            if conflict else ""),
                        head=pr.get("head_sha") or "",
                        head_pushed_at=pr.get("head_pushed_at"))
                    ob["presentation"] = presentation
                    ob["presented_to"] = presented_to
                    ob["expand_at"] = expand_at
                    if confirm:
                        ob["confirm_reviewer"] = confirm
                    if presentation == "expanded":
                        ob["evidence"] += \
                            "（超时扩呈现：全体适格成员可认领）"
                    if confirm_meta_blocked:
                        ob["evidence"] += "（原复核者在复核行 meta excluded 内，确认定向不成立，按普通第二审池呈现，三面同判据，板行 4746）"
                    obs.append(ob)
            else:
                # merge-ready 终审派合入者（3554）；维护人型路由
                # 走 merge_ready_routing 单点（不派 approver）。
                _route = merge_ready_routing(
                    dict(pr, repo=repo, number=num), rows, ref, approvers,
                    v['value'], v.get('by'), author,
                    review_excluded(pr, author, approvers, second_stage=True))
                if _route is None:
                    _route = {"assignee": approvers[1] if len(approvers) >= 2 else approvers[0], "subtype": "merge-ready", "evidence": f"verdict {v['value']} by {v.get('by')}", "command": f"审查通过，合入者跑 team merge {ref} 合入目标分支（正门机械核 verdict 链并删源分支读回）"}
                if _route.get("note"):
                    notes.append(_route["note"])
                else:
                    obs.append(_ob("review", "pr", ref, at, origin=origin, head=pr.get("head_sha") or "", head_pushed_at=pr.get("head_pushed_at"), **_hold_susp(ref), **_route))
        else:
            suspended = suspended_review_signal(pr)
            if suspended is not None:
                # 同头挂起去重（板行 4767，判据正本 rules.reviewhold）：
                # 已审毕挂起等新头，不重复派生审查行；冲突义务照常。
                notes.append(f"{ref} 同头挂起续审去重：by {suspended.get('by')} "
                             f"已审毕当前头 {(pr.get('head_sha') or '')[:8]} 并挂起，"
                             "不重复派生审查行，等作者推新头")
                continue
            stale = [x for x in pr.get("verdicts") or []
                     if x.get("value") == "changes"]
            kind = "re-review" if stale else "review"
            at = created
            if rework_signal:
                # 正文类返工待复审：排队时刻以信号时刻计（扩
                # 呈现 30 分钟自回执起算，不自 PR 创建/打回起）。
                at = parse_time(rework_signal.get("at")) or created
            elif stale:
                at = parse_time(pr.get("head_pushed_at")) or created
            # 已认领撤池（by940528-sudo/muse-ops#297）：同 ref 有未 done 审查租约行且
            # owner 非 pool/作者＝已有人认领，义务定向进认领者收件箱、
            # 不再进池供他人认领（防双审）；pool 存量行不算已认领。
            _review_rows = [r for r in rows if r.get("state") not in
                ("done", "archived") and teamlib.normalize_ref(r.get("ref") or "")
                == teamlib.normalize_ref(ref) and (r.get("kind") == "review"
                or teamlib.is_review_row(r))]
            # meta excluded 并入（4746）：呈现/claim 同判据，认领者在名单内按误认领留池。
            excluded = merge_row_excluded(review_excluded(pr, author), _review_rows)
            claimed = None
            for r in _review_rows:
                # 作者/推头者误认领不算已认领撤池（板行 3462）：
                # 义务留池供适格者，claim 现查同判据硬拒本人。
                if r.get("owner") in (None, "", "pool") \
                        or r.get("owner") in excluded:
                    continue
                claimed = r
                break
            presentation, presented_to, expand_at = _review_presentation(
                rows, heartbeats, author, at, now, excluded)
            ob = _ob(kind, "pr", ref, at,
                     assignee=claimed["owner"] if claimed else None,
                     pool=claimed is None,
                     subtype="rework-done" if rework_signal else "",
                     cycle=(f"changes@{int(parse_time(v.get('at')))}"
                            if rework_signal else ""),
                     excluded=excluded,
                     evidence=(f"已认领审查（板行 {claimed['id']}，"
                               f"owner={claimed['owner']}），已撤池"
                               if claimed else
                               f"打回后作者 {author} 返工完成回执"
                               "（头未变）待复审"
                               if rework_signal else
                               "open PR 待审" if kind == "review"
                               else "打回后新头待复审"),
                     command=(f"team claim {ref} 认领后先留接审、审当前头"
                              if claimed is None
                              else "已接审，审当前头并 /verdict 落痕"),
                     origin=origin,
                     suspended=conflict or teamlib.normalize_ref(ref) in held_refs,
                     suspend_reason=(
                         f"hold 暂停：{held_refs[teamlib.normalize_ref(ref)]}"
                         if teamlib.normalize_ref(ref) in held_refs else
                         f"与目标分支 {pr.get('base_ref')} "
                         "冲突，解冲突后恢复审查建议"
                         if conflict else ""),
                     head=pr.get("head_sha") or "",
                     head_pushed_at=pr.get("head_pushed_at"))
            if claimed is None:
                ob["presentation"] = presentation
                ob["presented_to"] = presented_to
                ob["expand_at"] = expand_at
                if presentation == "expanded":
                    ob["evidence"] += "（超时扩呈现：全体适格成员可认领）"
            else:
                ob["claimed_row"] = claimed.get("id")
            obs.append(ob)

    # 板行决断行覆盖表（3D）：合同 decide 的认领载体是板行
    # decide 行（claim <ref> 落行，CAS/gen 防双裁）。有活决断行
    # 覆盖的合同 decide 由板行段呈现（不双份）；已有 done 决断
    # 行＝已裁，合同义务消解。ref 归一比对（板行短称 ops#N）。
    decide_live, decide_done = _decide_coverage(rows)
    degraded_live = _degraded_coverage(rows)

    # 待关判据全集：work 派生与文员直关/面板共用 close_rule
    # 同一推导（ops#639）；归档行是判据必要一半（done 即归档），
    # 由快照 board_archived 子集注入，缺席时只判活板面。
    pending_close = close["verdicts"]

    # --- 工单合同义务：work / close / decide / degraded(unknown 谓词)
    for c in contracts or []:
        ref = f"{c.get('repo')}#{c.get('number')}"
        issue = fx.issue(ref)
        if issue is None:
            notes.append(f"{ref} 合同在册但工单事实未取到")
            continue
        if issue.get("state") == "closed":
            continue                      # 已关：义务随事实消解（陈旧回收）
        created = parse_time(issue.get("created_at")) or now
        origin = c.get("origin") or ""
        _cc = close["contract_close"].get(ref) or {}
        close_ok = bool(_cc.get("ok"))
        close_unknown = bool(_cc.get("unknown"))
        close_detail = _cc.get("detail") or []
        if c.get("close_when") and close_ok:
            # 关单 PR 维度（ops#592）：关联 PR 未终结不派 close
            # 义务，缺环进 notes 呈现，PR 终结后下轮重判。
            open_prs = _cc.get("open_linked_prs") or []
            if open_prs:
                notes.append(
                    f"{ref} close_when 全真但关联 PR 未终结"
                    f"（{'、'.join(open_prs)}），不关单，缺环待 PR 合入/关闭")
                continue
            obs.append(_ob("close", "issue", ref, created, pool=True,
                           evidence="close_when 全真: " + "; ".join(
                               f"{d['pred']}=true" for d in close_detail),
                           command="证据齐关单", origin=origin,
                           **_hold_susp(ref)))
            continue
        needs_ok, needs_unknown, needs_detail = eval_all(
            c.get("needs"), fx, now, ctx=ref, board=rows,
            contracts=contracts)
        if needs_unknown or (c.get("close_when") and close_unknown):
            bad = [d for d in needs_detail + close_detail
                   if d["value"] is None]
            # 已认领/已有活 check 行覆盖则撤池（板行 3640 必改 2）：
            # 不抑制则已认领 degraded 继续占池呈现与 doorbell
            # 可认领计数、他人 claim 吃 contention。
            if teamlib.normalize_ref(ref) not in degraded_live:
                obs.append(_ob(
                    "degraded", "issue", ref, created, pool=True,
                    subtype="predicate-unknown",
                    excluded=[c.get("author")] if c.get("author")
                    else [],
                    evidence="; ".join(
                        f"{d['pred']}: {d['reason']}" for d in bad),
                    command=f"team claim {ref} 认领落 check 行，"
                            "补齐事实后重新求值",
                    origin=origin, **_hold_susp(ref)))
        elif needs_ok and teamlib.normalize_ref(ref) not in covered:
            # 审查期不重复派 work（板行 4384 裁 B，
            # by940528-sudo/muse-ops#609）：实施行 done 后 PR
            # 审查期审查行 ref 为 PR 号、工单不在 covered 集，
            # needs 全真会重复派 work。已有显式关联 open PR
            # 时实施面由 PR 链（review/rework/conflict）承接，
            # 不派 work，缺环进 notes（与 close 分支同形态、
            # 同 rules.close 单点判据）；PR 合入/关闭后
            # 下轮重判，剩余实施面照常派生。仅提及未显式 关联不挡（显式关联口径）。
            open_prs = close["open_linked_by_ref"].get(ref) or []
            verdict = pending_close.get(ref) or {}
            if open_prs:
                notes.append(
                    f"{ref} needs 全真但关联 PR 未终结"
                    f"（{'、'.join(open_prs)}），实施面由 PR 链"
                    "承接，不派 work，缺环待 PR 合入/关闭")
            elif verdict.get("pending_close"):
                # 待关形态不重复派 work（板行 4456，4454 裁定
                # 第 1 条，实证 by940528-sudo/muse-ops#611 行
                # 4451）：实施行全终结＋关联 PR 已终结、单据
                # 未关的窗口里 needs 仍全真，系统不得一边判
                # 待关一边派新活；缺环进 notes，后续由文员
                # 直关/close 义务承接。4384 裁 B 第 3 条修订：
                # PR 终结后照常派生仅限待关不成立的剩余实施
                # 面（无实质终结行/未全终结/常设豁免，豁免与
                # close_rule verdicts 同口径）。
                row_ids = "、".join(
                    str(i) for i in verdict.get("row_ids") or [])
                notes.append(
                    f"{ref} needs 全真但待关成立（实质行 "
                    f"{row_ids} 全终结且无未合显式关联 PR），"
                    "不派 work，缺环待文员直关/close 义务承接")
            else:
                obs.append(_ob("work", "issue", ref, created,
                               pool=True,
                               evidence="needs 全真且无板行覆盖",
                               command=f"team claim {ref} 认领开工，"
                                       "先读 origin 出处",
                               origin=origin, **_hold_susp(ref)))
        decide = c.get("decide")
        if decide:
            decider = c.get("decider") or "pool"
            nref = teamlib.normalize_ref(ref)
            # 已裁/已默认生效/板行接管三态抑制（3D）：默认生效
            # 记录由文员落标记评论、worldio 补取为
            # issue.decide_defaulted；板行接管时义务在板行段呈现。
            if issue.get("decide_defaulted"):
                notes.append(f"{ref} decide 默认裁定已生效留痕，"
                             "义务消解")
            elif nref in decide_done:
                notes.append(f"{ref} decide 已由板行 "
                             f"{decide_done[nref].get('id')} 裁决，"
                             "义务消解")
            elif nref in decide_live and (
                    decider == "pool"
                    or teamlib.row_decider(decide_live[nref]) == decider):
                pass  # 板行段 decide 义务呈现（decider 对齐才算送达）
            elif decider in ("bai0", "user"):
                relay.append({"ref": ref, "decider": decider,
                              "question": decide.get("question", ""),
                              "due": decide.get("due"),
                              "origin": origin, "created_at": created})
            else:
                due = parse_time(decide.get("due"))
                overdue = due is not None and now >= due
                parties = list(c.get("involved") or []) + (
                    [c["author"]] if c.get("author") else [])
                ev = decide.get("question", "")
                if decide.get("default"):
                    ev += (f"；到期默认：{decide['default']}"
                           + ("（已到期，无人接管将由文员执行"
                              "默认并留痕）" if overdue else ""))
                _directed = decider != "pool"
                ob = _ob(
                    "decide", "issue", ref, created,
                    assignee=decider if _directed else None,
                    pool=not _directed,
                    excluded=parties,
                    evidence=(f"decider={decider} 专属：{ev}"
                              if _directed else ev),
                    command=(f"team claim {ref} 落决断行认领裁决"
                             "（认领即唯一裁决者，CAS/gen 防双裁；"
                             "当事人回避"
                             + (f"；只 decider {decider} 本人可认领"
                                if _directed else "") + "）"),
                    origin=origin, **_hold_susp(ref))
                ob["due"] = due
                ob["default"] = decide.get("default") or ""
                ob["decider"] = decider
                ob["question"] = decide.get("question", "")
                obs.append(ob)

    # --- touches 重叠冲突（§4.3.5）：两开放合同 touches glob
    # 重叠 -> 后到者 conflict 义务（协调合并序或改范围）。判读
    # 只用合同面（零新增 REST）；PR 文件面重叠不在本件范围。
    touched = []
    for c in contracts or []:
        ref = f"{c.get('repo')}#{c.get('number')}"
        issue = fx.issue(ref)
        if issue is None or issue.get("state") == "closed":
            continue
        globs = [g for g in c.get("touches") or [] if g]
        if globs:
            touched.append((parse_time(issue.get("created_at")) or now,
                            c.get("number") or 0, ref, c, globs))
    touched.sort(key=lambda x: (x[0], x[1]))
    for i, (created_i, _n, ref_i, c_i, globs_i) in enumerate(touched):
        hits = []
        for _cj, _nj, ref_j, _c_j, globs_j in touched[:i]:
            pair = [(a, b) for a in globs_i for b in globs_j
                    if _touches_overlap(a, b)]
            if pair:
                hits.append((ref_j, pair))
        if not hits:
            continue
        author_i = c_i.get("author") or ""
        member_author = author_i if re.fullmatch(r"bai\d+", author_i) \
            and author_i != "bai0" else ""
        ev = "；".join( f"touches 与 {ref_j} 重叠（"
            + "、".join(f"{a}∩{b}" for a, b in pair[:3]) + "）"
            for ref_j, pair in hits)
        obs.append(_ob(
            "conflict", "issue", ref_i, created_i,
            assignee=member_author or None, pool=not member_author,
            subtype="touches-overlap", evidence=ev,
            command="与先到单协调合并序或改 touches 范围后更新合同",
            origin=c_i.get("origin") or "", **_hold_susp(ref_i)))

    # --- 板行义务：work(ready/claimed) / stale-lease / unblock
    # /hold 暂停行（meta hold 非空）义务标 suspended：呈现面可见
    # 挂起原因，但不进池建议/收件箱催办（/ready 清除后恢复）。
    by_id = {r.get("id"): r for r in rows}
    archived_ids = {r.get("id") for r in rows
                    if r.get("state") == "archived"}
    live_by_id = {i: r for i, r in by_id.items()
                  if r.get("state") != "archived"}
    # 合同 decider 回退（A5 存量行）：板行无 meta decider 但合同
    # 机读头 decider=baiN 时，呈现按专属定向 decider 本人、不进
    # 他人池（3485 型送达事故的存量面；认领门正本仍是行 meta）。
    _contract_decider = {}
    for c in contracts or []:
        _d = c.get("decider") or ""
        if _d and _d not in ("pool", "user"):
            _contract_decider[teamlib.normalize_ref(
                f"{c.get('repo')}#{c.get('number')}")] = _d
    for r in rows:
        state = r.get("state")
        if state in ("done", "archived"):
            continue
        created = float(r.get("updated") or now)
        hold = _row_meta(r).get("hold") or ""
        # 挂起判据唯一口径（by940528-sudo/muse-ops#518 板行
        # 3622，等待期删除见 ops#526 板行 3707）：hold／
        # blocked_by 未解任一，板行义务（decide/work/
        # stale-lease）一律挂起带
        # 原因，与 team claim 硬拒、team next 池呈现同口径；
        # 门铃 claimable_pool 只消费 suspended 标记，不另核
        # 被卡。blocked 判解走 teamlib.blocked_resolved（沿
        # superseded_by 链、归档号算解）。
        _blocked = r.get("blocked_by") or []
        if hold:
            _reason = f"hold 暂停：{hold}"
        elif _blocked and not teamlib.blocked_resolved(
                _blocked, live_by_id, archived_ids):
            _names = "、".join(
                f"#{b}" if isinstance(b, int) else str(b)
                for b in _blocked)
            _reason = (f"前置未满足（blocked_by {_names}），"
                       "解锁后恢复")
        else:
            _reason = ""
        susp = {"suspended": bool(_reason),
                "suspend_reason": _reason}
        # 板行 decide 行（3D）：派生面与 team claim/回收同口径——
        # 池行进池当事人排除（teamlib.row_parties 唯一判据）、
        # 已认领撤池定向裁决者（双认领只一裁的派生面，落盘
        # CAS 在 team claim）；前置未满足/hold 挂起
        # 不进池建议（team claim 对 blocked 行硬拒，同口径）。
        # 到期默认执行归 reconciler 回收动作（meta defaulted 留痕），derive 只呈现不重复出动作。
        if r.get("kind") == "decide":
            parties = teamlib.row_parties(r)
            meta_r = _row_meta(r)
            due = parse_time(r.get("due"))
            overdue = due is not None and now >= due
            bits = [r.get("title", "")]
            if due is not None:
                bits.append(f"到期 {int(due)}")
            if meta_r.get("default"):
                bits.append(f"默认：{meta_r['default']}"
                            + ("（已到期，默认裁定将由工具机械"
                               "生效并留痕）" if overdue else ""))
            if meta_r.get("no_default") == "1":
                bits.append("不走默认（bai0 专属/无先例首例）")
            ev = "；".join(b for b in bits if b)
            dsusp = susp  # 挂起判据正本见上方 susp（ops#518）
            if state in ("ready", "open") and r.get("owner") in (
                    "pool", "", None):
                _dec = teamlib.row_decider(r) or _contract_decider.get(
                    teamlib.normalize_ref(r.get("ref") or ""), "")
                ob = _ob("decide", "board", str(r.get("id")), created,
                         assignee=_dec or None, pool=not _dec,
                         excluded=parties,
                         evidence=(f"decider={_dec} 专属：{ev}"
                                   if _dec else ev),
                         command=(f"team claim {r.get('id')} 认领裁决"
                                  f"（只 decider {_dec} 本人可认领）"
                                  if _dec else
                                  "认领即唯一裁决者（CAS/gen 防双裁）"),
                         **dsusp)
                ob["due"] = due
                ob["default"] = meta_r.get("default", "")
                ob["decider"] = _dec or "pool"
                if teamlib.is_broadcast(r):
                    ob["broadcast"] = True
                obs.append(ob)
            elif state in ("doing", "claimed") and r.get("owner") \
                    and r.get("owner") != "pool":
                ob = _ob("decide", "board", str(r.get("id")), created,
                         assignee=r["owner"], excluded=parties,
                         evidence=f"已认领裁决（板行 {r.get('id')}）：{ev}",
                         command="裁决并回帖证据后 done 本行",
                         **dsusp)
                ob["claimed_row"] = r.get("id")
                ob["due"] = due
                ob["default"] = meta_r.get("default", "")
                ob["decider"] = teamlib.row_decider(r) or "pool"
                obs.append(ob)
            continue
        # 审查租约行不另派 work：PR 段 review/re-review 义务已覆盖
        # （认领撤池定向认领者），双份会让收件箱同一活出现两次。
        is_review = r.get("kind") == "review" or teamlib.is_review_row(r)
        if state in ("ready", "open") and r.get("owner") in ("pool", "", None):
            if not is_review:
                _roster = teamlib.broadcast_roster(r) \
                    if teamlib.is_broadcast(r) else []
                if _roster:
                    # 名册广播行（板行 3831）：按 roster 派逐人
                    # 份额义务进各人收件箱（assignee 定向、非池
                    # 认领），team share 登记/豁免后该人义务
                    # 自动消解；全齐派一条池关行义务。判据唯一
                    # 正本 teamlib.broadcast_missing。义务 id
                    # 以 subtype 带成员区分，防逐人义务同键合并。
                    _missing = teamlib.broadcast_missing(r)
                    if _missing:
                        for _m in _missing:
                            _sob = _ob(
                                "work", "board", str(r.get("id")),
                                created, assignee=_m, pool=False,
                                subtype=f"broadcast-share:{_m}",
                                evidence=r.get("title", ""),
                                command=(
                                    "广播份额：办完回帖后 team share "
                                    f"{r.get('id')} --evidence "
                                    "<回帖链接> 自记份额"),
                                **susp)
                            _sob["broadcast"] = True
                            _sob["roster"] = _roster
                            _sob["missing"] = _missing
                            obs.append(_sob)
                    else:
                        _cob = _ob(
                            "work", "board", str(r.get("id")),
                            created, pool=True,
                            subtype="broadcast-close",
                            evidence=r.get("title", ""),
                            command=(
                                "广播份额已齐：team claim "
                                "--close-broadcast "
                                f"{r.get('id')} 关行"),
                            **susp)
                        _cob["broadcast"] = True
                        _cob["roster"] = _roster
                        _cob["missing"] = []
                        obs.append(_cob)
                else:
                    _wob = _ob("work", "board", str(r.get("id")),
                               created, pool=True,
                               evidence=r.get("title", ""),
                               excluded=teamlib.row_excluded(r),
                               command="池内认领", **susp)
                    if teamlib.is_broadcast(r):
                        # 存量无名册广播行（板行 3597）：义务带
                        # 机器标记，门铃/claimable 按标记排除。
                        _wob["broadcast"] = True
                        _wob["command"] = "广播行勿认领，全员齐后关行"
                    obs.append(_wob)
        elif state in ("doing", "claimed") and r.get("owner") \
                and r.get("owner") != "pool":
            pushed, known = _branch_fact(fx, r)
            verdict = lease_verdict(
                r, now, branch_pushed_at=pushed, branch_fact_known=known,
                by_id=live_by_id, archived_ids=archived_ids)
            if verdict["unknown"]:
                notes.append(
                    f"板行 {r.get('id')} 分支 {r.get('branch')} 推送"
                    "事实 unknown，stale-lease 不判（不误判）")
            if verdict["stale"]:
                lease = float(r.get("lease_until") or 0)
                ob = _ob("stale-lease", "board", str(r.get("id")),
                         lease, pool=True,
                         excluded=[r["owner"]],
                         evidence=f"租约过期 owner={r['owner']} "
                                  "且分支无新推送（双条件）",
                         command="送回池供认领，原行留痕", **susp)
                ob["from_owner"] = r["owner"]
                ob["expected_gen"] = r.get("gen")
                obs.append(ob)
            elif not is_review:
                obs.append(_ob("work", "board", str(r.get("id")), created,
                               assignee=r["owner"],
                               evidence=r.get("title", ""),
                               command="在办行续做", **susp))

    # --- unblock 聚合（3D）：一阻塞行一义务，等待者聚合呈现
    # （EXP-0007：等谁/等什么/已等多久一处写明）。等待来源两路：
    # 板行 blocked_by、合同 needs 未满足谓词（目标单有成员板行
    # 覆盖时归该行）。池阻塞行不派 unblock（池 work 义务覆盖，
    # 无人是「卡别人」的行主）。等待者全 hold 时义务挂起
    # （预期等待不催办）；阻塞行自身被卡时证据注明 链根方向，行主先看自己被谁卡。
    waiters = {}  # blocker_id -> [{label, created, active}]
    def _waiter_active(row):
        return not _row_meta(row).get("hold")
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        for blocker_id in r.get("blocked_by") or []:
            if not isinstance(blocker_id, int):
                continue
            waiters.setdefault(blocker_id, []).append({
                "label": f"板行 {r.get('id')}",
                "created": float(r.get("updated") or now),
                "active": _waiter_active(r)})
    cover_row = {}
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        for v in (r.get("ref"), r.get("wo")):
            if v:
                cover_row.setdefault(teamlib.normalize_ref(str(v)), r)
    for c in contracts or []:
        ref = f"{c.get('repo')}#{c.get('number')}"
        issue = fx.issue(ref)
        if issue is None or issue.get("state") == "closed":
            continue
        _ok, _unk, detail = eval_all(
            c.get("needs"), fx, now, ctx=ref, board=rows,
            contracts=contracts)
        for d in detail:
            if d["value"] is not False:
                continue
            p = parse_predicate(d["pred"])
            if not p or not p["args"]:
                continue
            brow = cover_row.get(teamlib.normalize_ref(p["args"][0]))
            if brow is None or brow.get("id") is None:
                continue
            waiters.setdefault(brow["id"], []).append({
                "label": ref,
                "created": parse_time(issue.get("created_at")) or now,
                "active": teamlib.normalize_ref(ref) not in held_refs})
    for blocker_id, ws in sorted(waiters.items()):
        b = by_id.get(blocker_id)
        if b is None or teamlib.dependency_terminal(b):
            continue
        if b.get("owner") in ("pool", "", None):
            continue
        ws_sorted = sorted(ws, key=lambda w: (w["created"], w["label"]))
        oldest = ws_sorted[0]["created"]
        labels = "、".join(w["label"] for w in ws_sorted[:5])
        if len(ws_sorted) > 5:
            labels += f" 等 {len(ws_sorted)} 件"
        ev = (f"卡住 {len(ws_sorted)} 件：{labels}；"
              f"最老已等 {max(0, int(now - oldest)) // 60} 分钟")
        b_blockers = [x for x in b.get("blocked_by") or []
                      if isinstance(x, int)
                      and not teamlib.dependency_terminal(
                          by_id.get(x))]
        if b_blockers:
            ev += ("；阻塞行自身被 "
                   + "、".join(f"#{x}" for x in b_blockers) + " 卡住")
        bhold = _row_meta(b).get("hold") or ""
        if bhold:
            susp = {"suspended": True,
                    "suspend_reason": f"hold 暂停：{bhold}"}
        elif not any(w["active"] for w in ws_sorted):
            susp = {"suspended": True,
                    "suspend_reason": "等待者均在预期等待（hold），"
                                      "/ready 恢复催办"}
        else:
            susp = {"suspended": False, "suspend_reason": ""}
        obs.append(_ob("unblock", "board", str(blocker_id), oldest,
                       assignee=b["owner"], evidence=ev,
                       command="先解阻塞行，下游在等", **susp))

    # --- degraded：心跳过期/能力降级，进池且涉事排除（§4.1）
    for member, hb in sorted((heartbeats or {}).items(),
                             key=lambda kv: _member_sort_key(kv[0])):
        at = parse_time((hb or {}).get("at", (hb or {}).get("epoch")))
        verdict = teamlib.degraded_verdict(member, hb, now)
        if verdict["degraded"]:
            obs.append(_ob("degraded", "member", member,
                           at or now, pool=True, subtype="heartbeat",
                           excluded=[member],
                           evidence=verdict["reason"]
                           or "心跳过期/能力降级",
                           command="池内认领处置（涉事成员除外）"))
    # 同 id 去重（同事实重复派生保留最早）
    dedup = {}
    for ob in obs:
        old = dedup.get(ob["id"])
        if old is None or ob["created_at"] < old["created_at"]:
            dedup[ob["id"]] = ob
    return list(dedup.values()), notes, relay


def _glob_prefix(glob):
    """glob -> 首个通配段前的字面段列表（重叠判读的保守近似）。"""
    out = []
    for seg in str(glob or "").split("/"):
        if any(ch in seg for ch in "*?["):
            break
        out.append(seg)
    return out


def _touches_overlap(a, b):
    """两 touches glob 是否重叠：字面前缀互为前缀（含相等）或
    fnmatch 互配。保守判读：宁可多派一条协调义务，不漏报同段
    双写（§4.3.5 所有权切分同口径）。"""
    import fnmatch
    pa, pb = _glob_prefix(a), _glob_prefix(b)
    n = min(len(pa), len(pb))
    if n and pa[:n] == pb[:n]:
        return True
    return fnmatch.fnmatch(str(a), str(b)) or \
        fnmatch.fnmatch(str(b), str(a))


def _heartbeat_gone(heartbeats, member, now):
    if not member or not heartbeats or member not in heartbeats:
        return False
    hb = heartbeats[member] or {}
    at = parse_time(hb.get("at"))
    return at is not None and now - at > heartbeat_stale_sec(member, hb, now)


def _branch_fact(fx, row):
    """行声明分支 -> (最新推送 epoch|None, 事实是否确知)。事实面有
    该分支条目即确知（同名跨仓取最新推送，保守续期）；无条目＝
    unknown，交 rules.lease.lease_verdict 不误判。"""
    branch = row.get("branch")
    if not branch:
        return None, True
    hits = [parse_time(b.get("head_pushed_at"))
            for (repo, name), b in fx.branches.items() if name == branch]
    hits = [h for h in hits if h is not None]
    if hits:
        return int(max(hits)), True
    return None, False


# 关单判读（close_when A 级/B 级提议/待关判据/直关//close 命令）
# 已并为 rules/close.py 单函数 close_rule（by940528-sudo/muse-ops#639，
# 终稿第 15 条），本文件只注入谓词求值并消费其 verdicts/
# contract_close/proposals，不再留第二套关单实现。


def decide_default_key(contract):
    """合同 decide 默认生效记录的幂等键：合同版本＋默认文本摘要
    ——条件/默认变更即新键、新记录（同 close 回执口径）。"""
    decide = (contract or {}).get("decide") or {}
    ev = hashlib.sha256(str(decide.get("default") or "").encode()
                        ).hexdigest()[:12]
    return f"decide-default:{contract_version(contract)}:{ev}"


def decide_default_body(contract, now):
    """合同 decide 到期默认生效记录评论（3D）：文员执行默认裁定
    时落此记录，机读标记供 worldio 补取消解义务、文员跨轮幂等。
    返回 (body, key)。"""
    decide = (contract or {}).get("decide") or {}
    key = decide_default_key(contract)
    due = parse_time(decide.get("due"))
    due_txt = (datetime.fromtimestamp(due, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ") if due is not None else "（未记）")
    body = (f"[文员] decide 到期默认裁定生效：问题「"
            f"{decide.get('question', '')}」到期（{due_txt}）"
            f"无人认领裁决，默认「{decide.get('default', '')}」"
            f"机械生效。本记录为默认执行证据；不服默认走新 "
            f"decide 行带新证据，不并行双裁。\n"
            f"合同版本 `{contract_version(contract)}`。"
            f"\n<!-- clerk:{key} -->")
    return body, key


def _dependency_graph(fx, board, contracts, now):
    """依赖图（§9 行为回归：world 快照呈现依赖图）：合同 needs
    边（谓词逐项满足态）＋板行 blocked_by 边（沿 superseded
    链判解，teamlib.blocked_resolved 同口径逐边判）。纯函数，
    与义务派生同事实面（EXP-0012：展示由同一事实生成）。"""
    rows = board or []
    by_id = {r.get("id"): r for r in rows}
    nodes, edges = [], []
    seen_nodes = set()

    def node(ref, typ, state):
        if ref not in seen_nodes:
            seen_nodes.add(ref)
            nodes.append({"ref": ref, "type": typ, "state": state})

    for c in contracts or []:
        ref = f"{c.get('repo')}#{c.get('number')}"
        issue = fx.issue(ref)
        node(ref, "issue", (issue or {}).get("state") or "unknown")
        _ok, _unk, detail = eval_all(
            c.get("needs"), fx, now, ctx=ref, board=rows,
            contracts=contracts)
        for d in detail:
            p = parse_predicate(d["pred"])
            to = p["args"][0] if p and p["args"] else d["pred"]
            node(str(to), "issue" if _REF.match(str(to)) else "pred",
                 "unknown")
            edges.append({"from": ref, "to": str(to), "kind": "needs",
                          "pred": d["pred"], "satisfied": d["value"]})
    for r in rows:
        if r.get("state") in ("done", "archived"):
            continue
        node(f"#{r.get('id')}", "board", r.get("state") or "")
        for b in r.get("blocked_by") or []:
            if not isinstance(b, int):
                edges.append({"from": f"#{r.get('id')}", "to": str(b),
                              "kind": "blocked_by", "pred": "",
                              "satisfied": False})
                continue
            node(f"#{b}", "board",
                 (by_id.get(b) or {}).get("state") or "unknown")
            edges.append({
                "from": f"#{r.get('id')}", "to": f"#{b}",
                "kind": "blocked_by", "pred": "",
                "satisfied": teamlib.blocked_resolved([b], by_id)})
    summary = { "edges": len(edges),
        "satisfied": sum(1 for e in edges if e["satisfied"] is True),
        "unsatisfied": sum(1 for e in edges if e["satisfied"] is False),
        "unknown": sum(1 for e in edges if e["satisfied"] is None),
    }
    return {"nodes": nodes, "edges": edges, "summary": summary}


def derive(facts, board, contracts, heartbeats, now, prev=None,
           proposal_records=None,
           archived_rows=()):
    """纯函数核心：-> {obligations, inbox, pool, suspended, relay,
    actions, metrics, notes, state}。state 回传下一轮作 prev（防抖）；
    actions 为 A 级提议（close/stale 须稳定 ≥2 次，§5），执行归 IO 层。"""
    fx = Facts(facts)
    # 关单判读单函数（ops#639）：verdicts/close_when/B 级提议
    # 同轮一次算齐，_candidates 与下方共用同一份，不各算。
    close = close_rule(
        facts, board, contracts, now=now, archived_rows=archived_rows,
        proposal_records=proposal_records,
        evaluate=lambda preds, ctx: eval_all(
            preds, fx, now, ctx=ctx, board=board,
            gate_pr_evidence=True, contracts=contracts))
    candidates, notes, relay = _candidates(
        fx, board, contracts, heartbeats, now,
        archived_rows=archived_rows, close=close)
    prev = prev or {}
    state, present = {}, []
    cand_ids = set()
    for ob in candidates:
        # 呈现面与 claim 面同判据（板行 3566）：当前头义务已
        # 有 done 派生认领行办结即不再呈现，不再出现「池里
        # 呈现 re-review、claim 却被幂等硬拒」的两面不一致；
        # 旧头 done 行不挡新头义务呈现。已认领定向义务
        # （claimed_row 在位）照常呈现给认领者收尾。
        if (ob.get("target") or {}).get("type") == "pr" and \
                not ob.get("claimed_row") and done_obligation_row(
                    board, obligation_id=ob.get("id") or "",
                    ref=(ob.get("target") or {}).get("ref") or "",
                    head=ob.get("head_sha") or "",
                    head_pushed_at=ob.get("head_pushed_at"),
                    kind=ob.get("kind") or "",
                    subtype=ob.get("subtype") or "") is not None:
            continue
        cand_ids.add(ob["id"])
        streak = (prev.get(ob["id"]) or {}).get("streak", 0) + 1
        shown = streak >= APPEAR_STREAK or now - ob["created_at"] >= APPEAR_AGE
        state[ob["id"]] = {"streak": streak, "absent": 0,
                            "obligation": ob, "shown": shown}
        if shown:
            present.append({**ob, "streak": streak, "dissolving": False})
    # 消解防抖：已呈现义务消失后多留一轮标 dissolving，次轮回收
    # （陈旧义务两轮 derive 内消失，§9 行为回归）；未呈现过的直接丢弃。
    for oid, old in prev.items():
        if oid in cand_ids or not old.get("shown"):
            continue
        absent = old.get("absent", 0) + 1
        if absent >= 2:
            continue
        ob = {**old["obligation"], "streak": old.get("streak", 0),
              "dissolving": True, "suspended": False, "suspend_reason": ""}
        state[oid] = {**old, "absent": absent}
        present.append(ob)

    # dissolving 只留 obligations/state/metrics 内部留痕，不进
    # pool/inbox 呈现面（muse-ops#500 裁定一、二）。
    pool = sorted((o for o in present if o["pool"]
                   and not o["suspended"] and not o["dissolving"]),
                  key=lambda o: (0 if o["target"]["type"] == "pr" else 1,
                                 o["created_at"], o["id"]))
    inbox = {}
    for ob in present:
        if ob["assignee"] and not ob["suspended"] \
                and not ob["dissolving"]:
            inbox.setdefault(ob["assignee"], []).append(ob)
    for lst in inbox.values():
        lst.sort(key=lambda o: (URGENCY.get(o["kind"], 9),
                                o["created_at"], o["id"]))
    # B 级提议（无合同旧单）与反馈统计；规则降 C 时 proposals 为空、
    # stats 仍出数（§5 周摘要出声面）。
    proposals, prop_stats = close["proposals"], close["proposal_stats"]
    for rule, st in sorted(prop_stats.items()):
        if st["demoted"]:
            notes.append(f"B 级规则 {rule} 驳回率 "
                         f"{st['reject_rate']:.0%}（样本 {st['sample']}）"
                         "超阈值，已自动降 C")
    actions = []
    for ob in present:
        if (ob["dissolving"] or ob["suspended"]
                or ob["streak"] < APPEAR_STREAK):
            continue
        if ob["kind"] == "close":
            # A 级：义务去抖满（APPEAR_STREAK，照旧不删）即出
            # 关单动作带逐项回执，无稳定期观察（ops#526 板行 3780）。
            ref = ob["target"]["ref"]
            receipt = (close["contract_close"].get(ref)
                       or {}).get("receipt")
            actions.append({"kind": "close-issue", "ref": ref,
                            "evidence": ob["evidence"],
                            "receipt": receipt})
        elif ob["kind"] == "stale-lease":
            actions.append({"kind": "return-to-pool",
                            "row": ob["target"]["ref"],
                            "from_owner": ob.get("from_owner"),
                            "expected_gen": ob.get("expected_gen"),
                            "evidence": ob["evidence"]})
    decide_live, decide_done = _decide_coverage(board)
    for c in contracts or []:
        decide = c.get("decide") or {}
        due = parse_time(decide.get("due"))
        ref = f"{c.get('repo')}#{c.get('number')}"
        issue = fx.issue(ref)
        # 板行决断行接管/已裁/已默认生效时不重复执行默认（3D）：
        # 接管后默认归板行载体（reconciler 回收动作），已裁/已生效不重演。
        if decide.get("default") and due is not None and now >= due \
                and (c.get("decider") or "pool") == "pool" \
                and issue is not None and issue.get("state") != "closed" \
                and not issue.get("decide_defaulted") \
                and teamlib.normalize_ref(ref) not in decide_live \
                and teamlib.normalize_ref(ref) not in decide_done:
            actions.append({"kind": "decide-default", "ref": ref,
                            "default": decide["default"],
                            "question": decide.get("question", ""),
                            "due": due,
                            "contract_version": contract_version(c),
                            "record_key": decide_default_key(c)})
    graph = _dependency_graph(fx, board, contracts, now)
    metrics = {"obligations": len(present), "pool": len(pool),
               "graph_edges": len(graph["edges"]),
               "graph_unsatisfied": graph["summary"]["unsatisfied"],
               "graph_unknown": graph["summary"]["unknown"],
               "inbox": {m: len(v) for m, v in sorted(
                inbox.items(), key=lambda kv: _member_sort_key(kv[0]))},
               "suspended": sum(1 for o in present if o["suspended"]),
               "by_kind": {k: sum(1 for o in present if o["kind"] == k)
                           for k in sorted({o["kind"] for o in present})},
               "proposals": prop_stats}
    return {"obligations": present, "inbox": inbox, "pool": pool,
            "suspended": [o for o in present if o["suspended"]],
            "relay": relay, "actions": actions, "proposals": proposals,
            # 待关判据数据推导（ops#574，板行 4456 补归档面）：
            # 与文员直关共用 close_rule verdicts 单点，面板读
            # 本字段标「待关」不再自算。archived_rows 为快照
            # board_archived 子集（open 单名下归档行）；调用方
            # 未注入时本表只含活板面判读，不得据缺席反推 「非待关」以外的结论。
            "pending_close": close["verdicts"],
            "dependency_graph": graph,
            "metrics": metrics,
            "notes": notes, "state": state}



# ---- 解冲突自合（ops#1086 裁定，板行 9964 工具落地）----
# 旧头 approve 链齐、仅因目标前进致冲突时，解冲突者经
# team merge --self-merge-conflict --old-head <旧头> 自合；
# 等价核机械通过才放行，核不准 fail-closed 回复审。判据
# 单点在本节：正门（写）与文员对账（读）同调。
SELF_MERGE_KIND = "conflict-resolution"
_CODE_EXTS = frozenset({
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".go", ".rs", ".java", ".c", ".h", ".cpp", ".hpp",
    ".sh", ".rb", ".php", ".swift", ".kt", ".sql"})


def old_head_chain(pr, old_head, old_pusher=""):
    """旧头 approve 链核：verdict 绑旧头、末次 changes 之后
    适格 approver（非作者/非旧头推头者）数须达 need（大件
    双人）。返回 dict(ok/approvers/need/big/missing)。"""
    pr = dict(pr or {})
    big, big_reason = big_change(pr)
    need = 2 if big else 1
    author = pr.get("author") or ""
    missing = []
    if big is None:
        missing.append(big_reason)
    if pr.get("machine_line_valid") is False:
        missing.append("PR 正文缺有效机读行，自合不放行")
    if pr.get("verdicts") is None:
        missing.append("verdict 事实未取到")
    verdicts = [v for v in pr.get("verdicts") or []
                if (v.get("head_sha") or "")
                and old_head.startswith(v["head_sha"])]
    verdicts.sort(key=lambda x: parse_time(x.get("at")) or 0)
    last_changes = None
    for i, v in enumerate(verdicts):
        if v.get("value") == "changes":
            last_changes = i
    approvers = []
    for v in verdicts[(last_changes + 1)
                      if last_changes is not None else 0:]:
        if v.get("value") not in ("approve", "approve-final"):
            continue
        by = v.get("by") or ""
        if by and by not in (author, old_pusher) \
                and by not in approvers:
            approvers.append(by)
    if verdicts and verdicts[-1].get("value") == "changes":
        missing.append("旧头最新 verdict=changes，无适格 approve 链")
    elif len(approvers) < need:
        missing.append(
            f"旧头适格 approve 不足（须 {need} 名，当前 "
            f"{'、'.join(approvers) or '无'}）：无旧头 approve "
            "链不许自合，回复审")
    return {"ok": not missing, "approvers": approvers,
            "need": need, "big": big, "big_reason": big_reason,
            "missing": missing}


def _patch_lines(patch):
    """unified diff -> (增行 Counter, 删行 Counter)，去行号
    与上下文、去尾空白（patch-id 口径归一）。"""
    from collections import Counter
    added, removed = Counter(), Counter()
    for line in (patch or "").splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added[line[1:].rstrip()] += 1
        elif line.startswith("-"):
            removed[line[1:].rstrip()] += 1
    return added, removed


def _is_code_file(path):
    base = str(path).rsplit("/", 1)[-1]
    if "_bundled" in str(path) or ".generated." in base:
        return False  # 生成物按源重生成档，非代码语义拼合
    ext = "." + base.rsplit(".", 1)[-1].lower() \
        if "." in base else ""
    return ext in _CODE_EXTS


def diff_equiv(old_files, new_files, whitelist=()):
    """新旧 diff 等价核：逐文件增删行归一化等价；偏差只许
    落在声明的白名单文件且非代码文件（代码偏差＝语义拼合
    嫌疑，必须复审）。files 为 compare API 形状
    [{filename, patch}]；patch 缺位（二进制/截断）记偏差
    fail-closed。返回 dict(ok/deviations/whitelisted)。"""
    def norm(files):
        out = {}
        for f in files or []:
            name = f.get("filename") or ""
            out[name] = (_patch_lines(f.get("patch"))
                         if f.get("patch") is not None else None)
        return out
    old, new = norm(old_files), norm(new_files)
    whitelist = set(whitelist or ())
    deviations, whitelisted = [], []
    for name in sorted(set(old) | set(new)):
        if old.get(name) == new.get(name) \
                and old.get(name) is not None:
            continue
        if name in whitelist and not _is_code_file(name):
            whitelisted.append(name)
        else:
            deviations.append(name)
    return {"ok": not deviations, "deviations": deviations,
            "whitelisted": whitelisted}


def self_merge_trace_valid(trace):
    """自合痕迹完整性：类型已知＋old_head 合式＋equiv=pass。
    无 self_merge 字段 valid=False 说明空（常规合入）。"""
    if not trace or not trace.get("self_merge"):
        return False, ""
    if trace["self_merge"] != SELF_MERGE_KIND:
        return False, f"merge-trace self_merge 类型 {trace['self_merge']} 未知"
    if not trace.get("old_head"):
        return False, "merge-trace 自合缺 old_head"
    if trace.get("equiv") != "pass":
        return False, "merge-trace 自合 equiv 非 pass（等价核未通过不得自合）"
    return True, ""


def self_merge_sampled(repo, number, whitelisted=()):
    """抽查判据：sha256(<仓>#<PR号>) mod 3 == 0，或带白名单
    偏差全数抽查（ops#1086 裁定 6）。"""
    if whitelisted:
        return True
    import hashlib
    h = hashlib.sha256(f"{repo}#{number}".encode()).hexdigest()
    return int(h, 16) % 3 == 0
