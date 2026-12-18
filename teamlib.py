#!/usr/bin/env python3
"""teamlib — team 与 clerk 的共享库（ops #27 外部评审第五节）。

为什么存在：team 与 clerk.py 各有一套板行／戳／ref／额度逻辑，返回形状
已经分歧（blocked_by 一边是整数一边是字符串、戳一边元组一边字典），
补丁越打越散。本库是唯一正本：Row 解析与序列化、ref、戳、额度线、
load、审查判定、常量，两边都只 import，不许再各写一份。

板行列（向后兼容，旧行缺列视为空）：
  id owner state blocked_by lease_until gen ref title updated
  kind src due holder meta branch next wo
- kind：work｜review｜ask｜veto｜silence｜check｜decide（状态机只认列，不认标题；
  decide＝决断池行：当事人 meta.parties＋发起人 src 回避、due 到期默认 meta.default）
- src：来源／请求人（代号或来源评论 id，幂等判据用）
- due：到期时刻 epoch（ask、等待、否决窗统一用它）
- holder：会话锁（代号/会话 id），空＝旧行未锁
- meta：k=v;k=v（值百分号编码），如 default、tier、chain、head、stale
- branch／next／wo（ops#261 Phase 0）：在办分支／下一步一句话／工单
  ref（如 ops#261），本人用 team note 写、next 呈现；只做交接现状，
  不进状态机判据
标题只做展示；去重、到期、状态机全部用列。

ref 统一为 <仓短名>#<号>（trpg#101、ops#27、pings#3）：GitHub 同仓内
issue 与 PR 共用编号空间，号即唯一定位线程。存量旧式（pr-N、issue-N、
<仓名>-pr-N 等）在读入时规范化；不带前缀的一律按 trpg（team 旧约）。
匹配只比规范化后的全等，不再「两式任一」。
"""
import calendar
import json
import os
import re
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, unquote

JST = timezone(timedelta(hours=9))

# 静态名单只作 presence 展示基线，不作任何身份门或成员回退：
# 人员集合的正本是 derive_members 现算（戳持有者 ∪ 板行 owner），
# 代号合法性看 MEMBER_SHAPE 形状——新人形状合法即准入，不靠往本
# 名单里补名（2026-12-11 用户裁定改推导；ops#193 定形状准入）。
MEMBERS = ("bai0", "bai1", "bai2", "bai3", "bai4", "bai5", "bai6",
           "bai7", "bai8", "bai9")  # 基线停更不挡人：bai10 起靠戳现算入集
VALID_OWNERS = MEMBERS + ("pool",)
# 代号形状唯一口径：署名/成员识别一律「bai+数字」，不写死编号段，
# 新人自动可认（team CLI 署名识别、clerk 署名正则同此口径，引用本常量，
# 不许各处再写一份编号段）。
MEMBER_SHAPE = r"bai\d+"
ACCOUNT_LOGIN = "by940528-sudo"  # 全队共用的 GitHub 登录名（不是成员代号）

# 身份识别唯一正本（by940528-sudo/muse-ops#500 裁定四）：全队
# 共用 GitHub 账号，login 分不出成员，禁止回退 login 冒充身份。
# 识别顺序：首 [baiX] 署名 -> Agent: baiN 机读行 -> 明示板行号
# 反查板行 owner -> 未知（空值）。worldio/ghread/team 共用。
_AUTHOR_PREFIX_RE = re.compile(r"^\[\s*(" + MEMBER_SHAPE + r")\b")
_AGENT_LINE_RE = re.compile(
    r"^Agent:[ \t]*(" + MEMBER_SHAPE + r")[ \t]*$", re.M)
_BOARD_ROW_RE = re.compile(r"板行\s*#?(\d+)")


def author_prefix(text):
    """文本首 [baiX] 署名前缀 -> 代号；认不出 None。"""
    m = _AUTHOR_PREFIX_RE.match(text or "")
    return m.group(1) if m else None


def agent_line(text):
    """文本内 Agent: baiN 机读行 -> 代号；无 None。"""
    m = _AGENT_LINE_RE.search(text or "")
    return m.group(1) if m else None


def identity_clues(text):
    """署名线索 -> (by, board_row)：by 认首署名/Agent 行，
    board_row 为文本明示的第一个板行号（by 已认出时仍带回
    供核对，调用方按顺序取舍）。"""
    by = author_prefix(text) or agent_line(text) or ""
    m = _BOARD_ROW_RE.search(text or "")
    return by, (int(m.group(1)) if m else None)


def resolve_identity(text, board_rows=None):
    """按裁定顺序识别作者/审查者代号；认不出返回空（未知，
    不回退共享 login）。board_rows 为板行 dict 列表，板行号
    反查 owner 以活板为准（owner 非代号形状不认）。"""
    by, row_id = identity_clues(text)
    if by:
        return by
    if row_id is not None:
        for r in board_rows or []:
            if r.get("id") == row_id:
                owner = r.get("owner") or ""
                return owner if re.fullmatch(MEMBER_SHAPE, owner) else ""
    return ""


def author_identity(title, body=""):
    """PR/issue 作者代号：标题首署名 -> 正文 Agent 行 -> 未知
    空值（不回退 login，by940528-sudo/muse-ops#500 裁定四）。"""
    return author_prefix(title) or agent_line(body) or ""

def member_sort_key(name):
    """代号排序唯一口径：按编号数值排，不按字典序——bai10/bai11
    字典序会排到 bai2 前（2026-12-13 用户指出白十一隐患）。
    非代号（pool 等）排在代号之后、彼此按字典序。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    return (0, int(m.group(1)), "") if m else (1, 0, name or "")


_CN_DIGITS = "零一二三四五六七八九"

def _cn_number(n):
    """非负整数转中文数字：11->十一、20->二十、21->二十一、101->一百零一。
    只供代号中文名生成，不作解析口径。"""
    if n < 10:
        return _CN_DIGITS[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return ("" if tens == 1 else _CN_DIGITS[tens]) + "十" + \
            (_CN_DIGITS[ones] if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        head = _CN_DIGITS[hundreds] + "百"
        if rest == 0:
            return head
        if rest < 10:
            return head + "零" + _CN_DIGITS[rest]
        return head + _cn_number(rest)
    return str(n)  # 千以上不造中文名，调用方回退代号本身


def member_chinese_name(name):
    """baiN -> 白<中文数字>（bai8->白八、bai10->白十、bai11->白十一）。
    中文名不是单字：模板/IDENTITY name 不许按两字截断或单字替换。
    非代号原样返回。"""
    m = re.fullmatch(r"bai(\d+)", name or "")
    if not m or int(m.group(1)) >= 1000:
        return name
    return "白" + _cn_number(int(m.group(1)))

T1_SEC = 60 * 60        # 成员存活／回收阈值：非 bai0 恒 15 分钟一轮，戳龄超 1 小时判静默（漏两轮仍在窗内）；bai0 恒 45 分钟放宽 2 小时，见 stamp_ttl_sec（板行 3384 裁定）
QUERY_SCHEMA_VER = 21    # 21＝by940528-sudo/muse-ops#596 板行 4250：新增只读查询 team ready（PR 就绪一句话判据，teamlib.pr_ready_verdict 唯一判据＋derive.verdict_chain 复用，teamquery.ready_result/fmt_ready 同 dict 双呈现）；team quota 顶部配额一句话（teamlib.rate_limit_verdict 区分 core/二级限流）＋周用量与 core 余量分行标注。20＝by940528-sudo/muse-ops#594 板行 4248：stuck 新增 progress_stalled 类（doing＋派单标记＋进度指针行，基准 max(dispatched, progress_at) 超 PROGRESS_STALL_SEC 30 分钟报进度停滞回明最后进度时刻/阶段/计数，patrol 按行落 pool 检查行 src=patrol-progress-stalled:<行号>）；row_view 增 progress 指针/时刻/阶段/计数。19＝by940528-sudo/muse-ops#577 板行 4168：静默检出阈值统一 3 小时改 2 小时（用户 2026-12-18 亲令），teamlib.STALE_THRESHOLD_SEC 单一正本，stale_unblocked/stale_entity/held_only/hold 豁免上限/巡查冷却同调；18＝by940528-sudo/muse-ops#571 板行 4144：stuck 新增 held_only_issue 类（open 单名下实质行已有终结、剩余活行全为 /hold 暂停且 hold 超 3 小时，patrol 按单落 pool 检查行 src=patrol-held-only:<ref>，处置＝证据齐关单/复测独立成行或事故重开/事件依赖 gate，不许关单挂未来时间窗）；stale_entity 的 hold 豁免加 3 小时上限（hold_at 超窗不再抑制，防无到期 hold 无限掩盖静默）；17＝by940528-sudo/muse-ops#559 板行 4021：stuck 撤 zombie_issue 类（板行全终结单未关改文员直关，巡查不报不落行），stale_entity 让位简化；16＝by940528-sudo/muse-ops#557 板行 4014：closed_issue_open_rows 整类豁免文员静默行（kind=silence/src=clerk-silence*，teamlib.is_silence_row 单点；静默行 ref 借挂 SILENCE_REF ops#198 已关单或借挂活行单随后关闭，均不再触发巡查关单收尾行循环再生，stuck 逐 ref 查询面同口径排除静默行）；15＝by940528-sudo/muse-ops#549 板行 3973：zombie_issue finding 增 entity_title、patrol 按单落 pool 收尾行 src=patrol-zombie-issue:<ref>（不再只进聚合巡查行），档案豁免改标题形态判读（teamlib.is_archive_title，子串「档案」误豁免 ops#547 整类修复）；14＝by940528-sudo/muse-ops#379 板行 3834 方案 C：stuck findings 新增 title_gate_mismatch 类（存量未 done 行标题门控声明与 blocked_by/hold 机读门控不一致，判据单点 teamlib.title_gate_errors 与 add/gate 同调）（原 12 号与 main 的 by940528-sudo/muse-ops#537 板行 3830 撞号顺延 13，又与 main 的 by940528-sudo/muse-pings#201 板行 3832 的 13 撞号，同步 main 解冲突顺延 14）；13＝by940528-sudo/muse-ops#379 板行 3832 stuck 时延预算与进度降级（方案 B）：跨仓取数收窄 open 列表轻快照、总预算缺省 55s、单请求超时 min(15s,剩余预算)，disclosures 新增 unknown_segments/budget_sec/elapsed_sec/xrepo_degraded，预算耗尽段 unknown 披露不当干净，本地板面段先行输出，逐 ref 查询面走 stuck_gh_query_refs 全 kind、本地 ages 预算降级与 ref 在途超时同列 unknown_segments（原 12 号与 main 的 ops#537 板行 3830 撞号，同步 main 顺延 13）；12＝by940528-sudo/muse-ops#537 板行 3830：stuck findings 新增 closed_issue_open_rows（反向僵尸：issue 已 closed 名下仍有 ready/doing 实质行，patrol 按单落 pool 收尾行 src=patrol-closed-issue:<ref>）；行级 stale_unblocked 接自动落行（patrol 按行落 pool 检查行 src=patrol-stale-row:<行号>，与 stale_entity 同机制，不再只进聚合巡查行）；11＝by940528-sudo/muse-ops#526 板行 3780：广播行 24h 预期等待窗删除，pool ready 广播行落行后下一轮即报 ready_unclaimed（不设等待窗）、expected_waiting 恒空（字段保留兼容）、broadcast_deadline 字段撤；10＝by940528-sudo/muse-ops#526 板行 3707：等待期功能删除（not_before 字段/long_pure_wait/未到期隐藏全删，存量 meta 残留不再判读，expected_waiting 只剩广播行项）；9＝by940528-sudo/muse-ops#499 板行 3417：stuck findings 新增 stale_entity（非阻塞单/PR 最后更新超 3 小时，单/PR 级含无行单，patrol 按对象落 pool 检查行、src=patrol-stale-entity:<ref> 机读计数；查询面 --json 口径版本，teamquery 输出 schema 字段，口径变更才递增、随 team_ver 一同分发）；8＝by940528-sudo/muse-ops#300 板行 3053：stuck 撤 pr_no_review_row/pr_changes_no_rework/pr_head_no_review 三类与 pr_facts_unknown 披露（derive review/rework/re-review 义务替代呈现）；7＝by940528-sudo/muse-ops#379 板行 2365：stuck findings 新增 zombie_issue（板行全 done 超 3 小时 issue 仍 open，巡检读单范围补僵尸单），旧 done 行 board_gh_conflict 逐行判据整类取代、disclosures 撤 gh_done_window_days；6＝by940528-sudo/muse-ops#379 板行 2330（用户 2026-12-13 23:41/23:45 亲令）：stuck findings 新增 long_pure_wait（not_before 剩余超 3 小时且无用户批准出处）与 stale_unblocked（ready 无未满足前置、updated 超 3 小时未动）两类，expected_waiting 只收 3 小时内或带批准出处的 not_before 并增 not_before_approved 字段；5＝by940528-sudo/muse-ops#286 板行 1912/1924 广播行（[全队]/[通知] 前缀或 meta broadcast=1）pool ready 归 expected_waiting 单列（entry 增 kind/broadcast_deadline 字段）、超 24h 未关再报 ready_unclaimed；4＝ops#286 板行 1807/1808 stuck 预期等待单列（expected_waiting 字段只增、不计卡住数）＋dangling_block 跳过 done 行；3＝ops#261 Phase 0 stuck 新增 blocker_idle 类别＋row_view 增 branch/next/wo（字段只增）；2＝ops#131 stuck 两型判据（findings 类别只增）
SCAN_CYCLE_SEC = 30 * 60
QUOTA_PERIOD_DAYS = 7
AUTO_ASSIGN_EXCLUDED = frozenset({"bai0"})  # bai0 不自动接活，只走点名行

# 自动行点名推进处置义务（by940528-sudo/muse-ops#509 板行 3524）：
# 工具生成的一切自动板行（评论捕手行、巡查 stale/异常行、文员
# needs-human 与其余自动落行）在行文模板里自带本段，由生成端
# 机械写入、不靠落行人手写（EXP-0001 确定归代码）。被自动行叫
# 起来的人处置终点不是核销自己这行，而是事项往前走一步：等
# 具体成员先落指名行给该成员（消费者是其本人 team next，
# EXP-0004；「在等谁」按板面/评论实据判，EXP-0006），等外部
# 条件写明等什么与到期动作（EXP-0007）。生成点统一走
# with_advance_duty 追加（幂等，已含标记不重复）；存量行不
# 追溯改写，新规矩自合入后生成的行起生效。
ADVANCE_DUTY_MARK = "【点名推进义务】"
AUTO_ROW_ADVANCE_DUTY = (
    ADVANCE_DUTY_MARK
    + "办结本行前先判本事项还在等谁：等具体成员的，先落指名行"
      "给该成员（写清等他做什么）再关本行；等外部条件的，写明"
      "等什么、到期动作（gate/blocked_by）；只核销本行、事项未"
      "推进的关行不算处置（by940528-sudo/muse-ops#509）")


def with_advance_duty(title):
    """自动行标题追加点名推进义务段（幂等）。空标题原样返回。"""
    title = (title or "").strip()
    if not title or ADVANCE_DUTY_MARK in title:
        return title
    return f"{title}；{AUTO_ROW_ADVANCE_DUTY}"


def effective_presentation(ob, now=None):
    """义务当前呈现态（板行 3156）：快照标 targeted 但 expand_at
    已过即 expanded，与 presentation_allows 同一时刻判读，供
    wakebrief 标签等呈现面现算，不信快照旧标记。"""
    if ob.get("presentation") != "targeted":
        return ob.get("presentation")
    expand_at = ob.get("expand_at")
    if now is None or expand_at is None:
        return "targeted"
    try:
        return "expanded" if float(now) >= float(expand_at) \
            else "targeted"
    except (TypeError, ValueError):
        return "targeted"


def presentation_allows(ob, member, now=None):
    """派生义务呈现判据唯一正本（板行 3156）：next 呈现、门铃池
    过滤与 team claim 共用。world 快照可能生成在扩呈现前、仍标
    presentation=targeted——判读必须带当前时刻核 expand_at，
    now>=expand_at 即按 expanded 放行，不等快照刷新；未到
    expand_at 只向 presented_to 名单开放。presented_to 为空＝
    不定向拦截（事实缺失不藏死义务）。excluded/bai0 排除由
    调用方判，本函数只判呈现范围，扩呈现不扩到被排除者。"""
    presented = ob.get("presented_to") or []
    if ob.get("presentation") != "targeted" or not presented:
        return True
    if member in presented:
        return True
    expand_at = ob.get("expand_at")
    if now is None or expand_at is None:
        return False
    try:
        return float(now) >= float(expand_at)
    except (TypeError, ValueError):
        return False


def confirm_review_block(ob, member, now=None):
    """确认复核适格判据唯一正本（板行 3312）：大件复核打回返工后
    首审复审通过、进入原复核者确认复核阶段（derive 义务带
    confirm_reviewer）时，未超时只许原复核者认领，他人硬拒并
    明示原因；到 expand_at（派生义务超时扩呈现时点，与呈现
    同一时刻）后扩到全体适格成员（作者/首审/bai0 排除仍由
    调用方判，本函数只判确认复核身份约束）。derive 呈现、
    claimable_by、team claim（ref 与板行号两路）同调本函数，
    不各写一份。expand_at 或 now 缺失＝无超时证据，按未超时
    判（只放原复核者），不凭事实缺失放行他人。返回拒绝说明
    或 None。"""
    confirm = (ob or {}).get("confirm_reviewer")
    if not confirm or member == confirm:
        return None
    expand_at = ob.get("expand_at")
    if expand_at is not None and now is not None:
        try:
            if float(now) >= float(expand_at):
                return None
        except (TypeError, ValueError):
            pass
    when = ""
    if expand_at is not None:
        try:
            when = ("，扩呈现时点 " + datetime.fromtimestamp(
                float(expand_at), JST).strftime("%m-%d %H:%M") + " JST")
        except (TypeError, ValueError, OverflowError, OSError):
            when = ""
    return (f"确认复核阶段：须原复核者 {confirm} 确认复核"
            f"（复核打回返工后首审复审已通过），未超时{when}，"
            f"{member} 不可认领；等原复核者认领或超时扩呈现后"
            "全体适格成员可认领")

BOARD_HDR = ("id\towner\tstate\tblocked_by\tlease_until\tgen\tref\ttitle"
             "\tupdated\tkind\tsrc\tdue\tholder\tmeta\tbranch\tnext\two")
ROW_KINDS = ("work", "review", "ask", "veto", "silence", "check", "decide")

# 派生义务 kind → 呈现/认领路径单一登记表（by940528-sudo/muse-ops#519
# 裁定 A 板行 3627）：derive 全部义务 kind 在此一处登记，team next
# 池呈现/收件箱/挂起段、doorbell claimable_pool 可认领计数与空轮
# 判定、team claim <ref> 可认领面、wakebrief 认领提示一律从本表
# 派生，不再各写一份字面名单（两处名单漂移正是 work-issue/
# degraded-issue 有计数无呈现、close/stale-lease 有计数无成员
# 消费者的根因，EXP-0012 展示与计数同源、EXP-0004 无成员消费者
# 不进成员计数）。新增 derive kind 必须先在此登记路径，枚举夹具
# （clerk/tests/obligation_routes_test.py）断言 derive 全部 kind
# 均有登记，未登记即测试失败。
# 字段：rank=next 池呈现序（审查/决断在 work 之前，裁定细则 3）；
# pool_targets=next 池派生呈现的 target.type（空＝不走派生池呈现，
# 板行载体/机器动作另见 board_carrier/machine）；inbox=assignee
# 本人收件箱派生呈现；suspended=挂起段呈现（target 限定同
# pool_targets，unblock 例外按板行目标）；claim_ref_targets=
# team claim <ref> 可认领的 target.type；count_targets=doorbell
# 成员可认领计数口径（含板行载体形态：呈现走板行、计数仍是一项，
# 与 next 池呈现项数对账；close/stale-lease 消费者是文员/IO
# 机器动作，恒空不计数）。
OBLIGATION_ROUTES = {
    "unblock": {"rank": 0, "pool_targets": (), "inbox": True,
                "suspended": True, "board_carrier": True,
                "machine": False, "claim_ref_targets": (),
                "count_targets": ()},
    "conflict": {"rank": 1, "pool_targets": ("pr", "issue"),
                 "inbox": True, "suspended": True,
                 "board_carrier": False, "machine": False,
                 "claim_ref_targets": ("pr", "issue"),
                 "count_targets": ("pr", "issue")},
    "rework": {"rank": 2, "pool_targets": ("pr",), "inbox": True,
               "suspended": True, "board_carrier": False,
               "machine": False, "claim_ref_targets": (),
               "count_targets": ("pr",)},
    "re-review": {"rank": 3, "pool_targets": ("pr",), "inbox": True,
                  "suspended": True, "board_carrier": False,
                  "machine": False, "claim_ref_targets": ("pr",),
                  "count_targets": ("pr",)},
    "review": {"rank": 4, "pool_targets": ("pr",), "inbox": True,
               "suspended": True, "board_carrier": False,
               "machine": False, "claim_ref_targets": ("pr",),
               "count_targets": ("pr",)},
    "decide": {"rank": 5, "pool_targets": ("issue", "board"),
               "inbox": True, "suspended": True,
               "board_carrier": True, "machine": False,
               "claim_ref_targets": ("issue",),
               "count_targets": ("issue", "board")},
    # work 两形态分路（裁定细则 1）：target=issue 无板行载体，
    # 走 next 池派生呈现＋claim <ref> 落租约行；target=board
    # 已有板行呈现，不进派生呈现防双份，计数仍计一项。
    "work": {"rank": 6, "pool_targets": ("issue",), "inbox": False,
             "suspended": True, "board_carrier": True,
             "machine": False, "claim_ref_targets": ("issue",),
             "count_targets": ("issue", "board")},
    # degraded 与 work 同构漏网（裁定细则 4）：issue 形态进池
    # 呈现＋claim <ref> 落 check 行（作者 excluded 硬拦不变）；
    # member 形态（心跳过期）同进池呈现供他人处置，无 ref
    # 不走 claim <ref>，呈现行 command 明示处置动作。
    "degraded": {"rank": 7, "pool_targets": ("issue", "member"),
                 "inbox": False, "suspended": True,
                 "board_carrier": False, "machine": False,
                 "claim_ref_targets": ("issue",),
                 "count_targets": ("issue", "member")},
    "close": {"rank": 99, "pool_targets": (), "inbox": False,
              "suspended": False, "board_carrier": False,
              "machine": True, "claim_ref_targets": (),
              "count_targets": ()},
    "stale-lease": {"rank": 99, "pool_targets": (), "inbox": False,
                    "suspended": False, "board_carrier": True,
                    "machine": True, "claim_ref_targets": (),
                    "count_targets": ()},
}
OBLIGATION_KINDS = tuple(OBLIGATION_ROUTES)


def _obligation_target_type(ob):
    return ((ob or {}).get("target") or {}).get("type") or ""


def obligation_route(ob):
    """义务的登记路径；未登记 kind 返回 None（呈现/计数/认领
    一律 fail-closed 不放行，靠枚举夹具在上线前拦下）。"""
    return OBLIGATION_ROUTES.get((ob or {}).get("kind"))


def obligation_rank(ob):
    route = obligation_route(ob)
    return route["rank"] if route else 99


def obligation_in_next_pool(ob):
    """next 池派生呈现判据（登记表唯一口径）。"""
    route = obligation_route(ob)
    return bool(route) and _obligation_target_type(ob) in \
        route["pool_targets"]


def obligation_in_inbox(ob):
    """本人收件箱派生呈现判据：work/degraded 无 assignee 不进
    收件箱（裁定细则 1），close/stale-lease 机器动作不进。
    例外：广播逐人份额义务（kind=work、subtype=
    broadcast-share:<本人>、assignee 定向，板行 3831）进
    本人收件箱——板行面只列缺席名单，份额义务须送达本人
    才不靠巡查催办。"""
    if (ob or {}).get("kind") == "work" and str(
            (ob or {}).get("subtype") or "").startswith(
            "broadcast-share:") and (ob or {}).get("assignee"):
        return True
    route = obligation_route(ob)
    return bool(route) and route["inbox"]


def obligation_suspended_presented(ob):
    """挂起段呈现判据：与池呈现同 target 限定（work-board
    挂起走板行面不双份，close/stale-lease 不进成员呈现）。"""
    route = obligation_route(ob)
    if not route or not route["suspended"]:
        return False
    if route["pool_targets"]:
        return _obligation_target_type(ob) in route["pool_targets"]
    return True


def obligation_member_counted(ob):
    """doorbell 成员可认领计数判据（与呈现同登记表派生）：
    close/stale-lease 机器消费者恒不计，空轮判定随之。"""
    route = obligation_route(ob)
    return bool(route) and _obligation_target_type(ob) in \
        route["count_targets"]


def obligation_claim_ref(ob):
    """team claim <ref> 可认领判据（登记表唯一口径）。"""
    route = obligation_route(ob)
    return bool(route) and _obligation_target_type(ob) in \
        route["claim_ref_targets"]

# 审查行判定正本（ops#93：team 与 clerk 原双份且语义分歧，此处唯一定义；
# clerk 侧改引在文员单）。kind 列是状态机正本：kind 非空只认 kind；
# 旧行 kind 为空时回退标题首标记（标题中段出现标记不算，防误判普通行）。
#
# 首标记归一（板行 3117）：存量标题标记写法不止 [复核]/[二审] 一种——
# [复审]（板行 3100 池两审第二审实证，旧标记集不认致 derive 把首审
# approve 误判终审派 merge-ready）、[复核/二审]、[复核/第二审]、
# [二审·重落]、[复审·补落]、裸前缀「复核 by…」都曾真实落板。故判据
# 不再逐字比对整串前缀，只取标题首标记的核心词：首个 [...]／【...】
# 内按 /·・-—:：空白 切出的第一段，或裸前缀核心词（后跟空白/冒号）。
# [复核确认·bai10]／[续办复核合入] 这类合入承接行核心词不是复核，
# 不误认第二审；中段提及（如「[审] …返工后[复审]指回」）核心词是
# 审，仍是一审，不许中段逃逸（板行 2318）。
REVIEW_MARK_CORES = frozenset({
    "审", "审查", "审合", "一审", "首审", "二审", "第二审",
    "复审", "再审", "复核", "终审", "合入"})
# 第二审核心词（板行 2976＋3117）：池两审的复核/二审环节。复审/再审
# 原指打回返工后的再审，但实证中已被用作池两审第二审标记（板行
# 3100）；两种读法下该行未办结前都不该向首审派 merge-ready（返工
# 再审行被原审查人认领时 derive 以「认领者＝approver」判终审放行，
# 见 derive 池两审判读），故一并认作第二审，宁可多等一审不同人
# 也不误合。kind 非空且非 review 时不算（kind 是状态机正本），
# kind 为空的存量行靠首标记认，本判据须独立覆盖 is_review_row
# 认不出的旧行，否则 derive 会把首审 approve 误派 merge-ready。
REVIEW_TITLE_PREFIXES = tuple(f"[{c}]" for c in
                              ("审", "审查", "审合", "一审", "首审", "二审",
                               "第二审", "复审", "再审", "复核", "终审",
                               "合入")) + ("审 ",)
SECOND_REVIEW_CORES = frozenset({
    "复核", "二审", "第二审", "复审", "再审", "终审"})
SECOND_REVIEW_MARKS = tuple(f"[{c}]" for c in
                            ("复核", "二审", "第二审", "复审", "再审", "终审"))
# 一审行判定正本（板行 2299）：同 ref 只许一张活一审行。复审/复核/
# 二审/返工是审查链后继环节，与一审行同 ref 并存合法，不计入一审
# 去重；审催行 kind=check 本就不算审查行。team add 写时拒重、team
# retype 转 review 守卫、文员对账事后销重、iolive 落盘去重共用本
# 判据，不另立解析。非一审只认首标记核心词（同上归一，[复核/二审]
# 等变体不再被误计一审挡新建）。
NON_FIRST_REVIEW_CORES = SECOND_REVIEW_CORES | {"返工"}
NON_FIRST_REVIEW_MARKS = tuple(f"[{c}]" for c in
                               ("复审", "复核", "二审", "返工"))
NON_FIRST_REVIEW_SRC_PREFIXES = ("xrepo-rereview-", "clerk-review-esc-")

_LEADING_MARK_RE = re.compile(r"^\s*[\[【]\s*([^\]】]{1,24}?)\s*[\]】]")
_BARE_MARK_RE = re.compile(
    r"^\s*(第二审|复核|二审|复审|再审|终审|首审|一审|审查|审合|合入|返工|审)"
    r"(?=[\s:：])")
_MARK_SPLIT_RE = re.compile(r"[/·・\-—:：\s]+")


def leading_mark_core(title):
    """标题首标记核心词（无首标记返回空串）。判据唯一实现，审查/
    一审/第二审三判据共用，不另立解析。"""
    t = title or ""
    m = _LEADING_MARK_RE.match(t)
    if m:
        parts = [x for x in _MARK_SPLIT_RE.split(m.group(1).strip()) if x]
        return parts[0] if parts else ""
    m = _BARE_MARK_RE.match(t)
    return m.group(1) if m else ""


def is_review_row(row):
    kind = (row.get("kind") or "")
    if kind:
        return kind == "review"
    return leading_mark_core(row.get("title") or "") in REVIEW_MARK_CORES


def is_first_review_row(row):
    if not is_review_row(row):
        return False
    if leading_mark_core(row.get("title") or "") in NON_FIRST_REVIEW_CORES:
        return False
    src = row.get("src") or ""
    return not src.startswith(NON_FIRST_REVIEW_SRC_PREFIXES)


def is_second_review_row(row):
    kind = (row.get("kind") or "")
    if kind and kind != "review":
        return False
    return leading_mark_core(row.get("title") or "") in SECOND_REVIEW_CORES


# add/retype 造行入口守卫（板行 3117）：kind=review（或 kind 空但标题
# 呈审查行形态）的行标题含第二审语义、却没被 is_second_review_row
# 认出时当场提示——这类行落板后 derive 不认第二审，首审 approve 会
# 被误判终审派 merge-ready（板行 3100 实证）。只提示不拒绝：首审行
# 标题正文提及「首审通过落复核行」是合法写法，硬拒会误伤；提示把
# 判据端到落行人面前，确属第二审就改首标记重落。team add 与
# team retype 转 review 同调本函数，不另写条件。
SECOND_REVIEW_SEMANTIC_WORDS = ("第二审", "二审", "复核", "复审",
                                "再审", "终审")


def second_review_mark_warning(kind, title):
    if kind and kind != "review":
        return None
    row = {"kind": kind or "", "title": title or ""}
    if not kind and not is_review_row(row):
        return None
    if is_second_review_row(row):
        return None
    hit = [w for w in SECOND_REVIEW_SEMANTIC_WORDS if w in (title or "")]
    if not hit:
        return None
    return ("⚠ 二审标记未识别：标题含" + "/".join(hit) +
            "语义但首标记不是 [二审]/[复核]/[复审]，derive 不会把"
            "本行认作第二审，首审 approve 可能被误判终审派 "
            "merge-ready；若本行就是第二审，请以 [二审] 前缀标题"
            "--supersedes 取代本行重落；若只是提及后续环节可忽略"
            "（板行 3117）")


# add/retype 造审查行入口守卫（板行 3611）：审查行 ref 与标题内
# PR 号不一致时落行前硬拒——实证板行 3609 ref 误写 ops#515、标题
# 为 ops#517 复核，claim 按 ref 现查硬拒、行落板即死，靠 supersedes
# 跨 ref 取代为 3610 才恢复。判据唯一正本在此，team add 与 team
# retype 转 review 同调，不另写条件。标题引用识别覆盖全称
# （by940528-sudo/muse-ops#517）、仓名/短名（muse-ops#517、
# ops#517）、仓名+PR（muse-pings PR #140）与裸 PR #N 四种写法；
# 标题含与 ref 一致的引用即放行（正文提及他 PR 不误伤），标题无
# 任何引用无从比对亦放行；只有「标题引用全与 ref 不一致」才拒，
# 拒绝明示 ref 与标题两处号码。kind 空但标题呈审查行形态的手工
# 行同受守卫，不许漏带 --kind 绕过（同板行 2318 口径）。
_TITLE_REF_RE = None


def _title_ref_re():
    global _TITLE_REF_RE
    if _TITLE_REF_RE is None:
        tokens = sorted(_REPO_TOKEN, key=len, reverse=True)
        alt = "|".join(re.escape(t) for t in tokens)
        _TITLE_REF_RE = re.compile(
            r"(?<![A-Za-z0-9_-])(?:"
            + re.escape(ACCOUNT_LOGIN) + r"/)?(" + alt + r")"
            r"(?:\s*PR)?\s*#(\d+)"
            r"|(?<![A-Za-z0-9_-])PR\s*#(\d+)",
            re.IGNORECASE)
    return _TITLE_REF_RE


def review_ref_title_mismatch(kind, ref, title):
    """审查行 ref 与标题内 PR 号不一致 -> 拒绝理由；一致/无从
    比对 -> None。"""
    if not is_review_row({"kind": kind or "", "title": title or ""}):
        return None
    parsed = parse_ref(ref)
    if parsed is None:
        return None
    want_short, want_num = parsed
    found = []          # (仓短名或 None, 号, 原文)
    for m in _title_ref_re().finditer(title or ""):
        if m.group(1):
            short = _REPO_TOKEN.get(m.group(1).lower())
            found.append((short, int(m.group(2)), m.group(0)))
        else:
            found.append((None, int(m.group(3)), m.group(0)))
    if not found:
        return None
    for short, num, _raw in found:
        if num == want_num and short in (None, want_short):
            return None
    shown = "、".join(raw for _s, _n, raw in found)
    return (f"审查行 ref {normalize_ref(ref)} 与标题内 PR 号不一致"
            f"（标题引用：{shown}），落板后 claim 按 ref 现查必硬拒"
            "成死行；请核对后改 --ref 或标题使两处号码一致再落"
            "（板行 3611）")


def live_first_review_rows(rows, ref, exclude_ids=()):
    """同 ref 未 done 一审行（ref 先规范化：trpg#372 与
    muse-trpg#372、by940528-sudo/muse-trpg#372 同判；跨仓同号
    靠规范化后的仓短名区分，不误伤）。done 行不挡新建——上一轮
    审查办结后同 PR 再开一审是合法新行。"""
    want = normalize_ref(ref)
    if not want:
        return []
    return [r for r in rows
            if r.get("state") != "done"
            and r.get("id") not in exclude_ids
            and normalize_ref(r.get("ref") or "") == want
            and is_first_review_row(r)]


# ---------- 硬依赖门控挂审查行（by940528-sudo/muse-ops#415 裁定，
# 板行 2274/2353） ----------
# 裁定：下游硬依赖（开工前提是上游成果已进目标分支，上游 PR 打回或
# 不合入则下游产出作废）的 blocked_by 一律挂对应 PR 的审查行（合入
# 才 done），不挂工作行（交件即 done，PR 未合入时门控自动解除、
# 下游提前开工）。软依赖（只需上游结论/裁定/交件内容）仍可挂工作
# 行/decide 行。判据唯一正本在此：team add/gate 与文员 /blocked
# 落门控时同调 hard_dep_warnings 当场提示，不靠落行人记裁定。

HARD_DEP_RE = re.compile(
    r"硬依赖|依赖|合入后|合入\s*(dev|main)|merged|前置.*合入|等.*PR.*合")


def corresponding_review_rows(rows, work_row):
    """工作行对应的活审查行：审查行标题带「板行<工作行号>」或带
    工作行 ref（如 ops#421，审查行标题惯例写出处单号）。只认活行；
    返工/复审等审查链后继行同属承接行，一并返回（改挂目标同为
    「合入才 done」的链上行）。"""
    tid = work_row.get("id")
    ref = normalize_ref(work_row.get("ref") or "")
    out = []
    for r in rows or ():
        if r.get("state") == "done" or r.get("id") == tid:
            continue
        if not (is_review_row(r)
                or (r.get("title") or "").startswith("[返工]")):
            continue
        title = r.get("title") or ""
        if re.search(rf"板行\s*{tid}(?!\d)", title):
            out.append(r)
        elif ref and ref in title.replace("muse-ops#", "ops#").replace(
                "muse-trpg#", "trpg#").replace("muse-pings#", "pings#"):
            out.append(r)
    return out


def hard_dep_warnings(rows, downstream_title, blocked_ids):
    """落门控时校验 blocked_by 目标，返回提示文案列表（空＝无提示）。

    目标是工作行（kind 空/work）且满足任一：①已有对应活审查行
    ——提示改挂审查行；②下游或目标标题含硬依赖语义——提示无审查
    行时先挂工作行占位并在 gate_reason 注明「待 PR 开出改挂审查
    行」。审查/decide/check 行目标不提示（软依赖合法挂法不误报）。
    提示不拦截落行：硬/软最终判据是「上游 PR 不合入时下游产出是
    否作废」，工具只把判据端到落行人面前。"""
    by_id = {r.get("id"): r for r in rows or ()}
    warns = []
    for b in blocked_ids or ():
        if not isinstance(b, int):
            continue
        tgt = by_id.get(b)
        if tgt is None or dependency_terminal(tgt):
            continue
        if (tgt.get("kind") or "") not in ("", "work"):
            continue
        if is_review_row(tgt):
            continue
        reviews = corresponding_review_rows(rows, tgt)
        if reviews:
            ids = "、".join(f"#{r['id']}（{r.get('ref') or '-'}）"
                            for r in reviews)
            warns.append(
                f"硬依赖门控提示：blocked_by #{b} 是工作行（交件即 "
                f"done），但已有对应审查行 {ids}——若下游开工前提是"
                "上游成果已进目标分支（上游 PR 不合入则下游产出作"
                "废），blocked_by 应改挂审查行（合入才 done），不"
                "挂工作行（by940528-sudo/muse-ops#415 裁定）；仅需"
                "上游结论/交件内容的软依赖可维持挂工作行")
        elif HARD_DEP_RE.search(downstream_title or "") or \
                HARD_DEP_RE.search(tgt.get("title") or ""):
            warns.append(
                f"硬依赖门控提示：blocked_by #{b} 是工作行且标题含"
                "硬依赖语义，暂无对应审查行——若下游开工前提是上游"
                "成果已进目标分支（上游 PR 不合入则下游产出作废），"
                "先挂工作行占位并在 gate_reason 注明「待 PR 开出改"
                "挂审查行」，PR 开出同动作改挂（by940528-sudo/"
                "muse-ops#415 裁定）；软依赖可维持")
    return warns


def review_done_block(row, downstream_ids, pr_status):
    """审查行置 done 前的解锁校验（ops#415 裁定第 3 条）：有下游
    blocked_by 挂本行时，只有 PR 已合入才许 done 解锁；PR 未合入
    （open 打回/返工中，或 closed 未合入）拒 done，须先把下游改挂
    审查链后继/承接行。pr_status 读不到（None/非 PR）返回提示串
    但不拒（不因网络读失败卡死关行，提示人工核 merged）。
    返回 (是否拒绝, 文案)；无下游或已合入返回 (False, "")。"""
    if not downstream_ids or not is_review_row(row):
        return False, ""
    ids = "、".join(f"#{i}" for i in downstream_ids)
    if pr_status and pr_status.get("is_pr") and pr_status.get("merged"):
        return False, ""
    if pr_status and pr_status.get("is_pr"):
        state = "已关闭未合入" if pr_status.get("state") == "closed" \
            else "仍 open 未合入"
        return True, (
            f"done refused: #{row.get('id')} 是审查行且下游 {ids} 的 "
            f"blocked_by 挂本行，但 {row.get('ref')} 的 PR {state}——"
            "审查行 done 会自动解锁下游，硬依赖满足条件是成果进目标"
            "分支而非审查办结（by940528-sudo/muse-ops#415 裁定）；"
            "先把下游 blocked_by 改挂审查链后继/承接行（返工/复审/"
            "decide 行），再 done 本行")
    return False, (
        f"notice: #{row.get('id')} 是审查行且下游 {ids} 挂本行，"
        f"{row.get('ref')} 的 PR merged 状态未读到——done 将解锁下"
        "游，请先人工核 PR 已合入，未合入先改挂下游承接行"
        "（by940528-sudo/muse-ops#415 裁定）")


# ---------- 标题门控与机读门控一致性（by940528-sudo/muse-ops#379
# 方案 C，板行 3834 池审收敛后实施） ----------
# 标题已明示的门控声明（前置行号/触发型押后）与机读字段
# （blocked_by/meta hold）不一致时，行呈现为可认领、认领者按
# 标题才知要等——登记实证：板行 1621 标题列 1490/1495/1496/
# 1503 全 done 后而 blocked_by 漏挂 1503；板行 2077 标题
# 「触发=题库优化完成，未触发不认领」无机读门控。判据唯一正本
# 在此：team add 落行前、team gate 改后终态、文员 /blocked
# 登记后（只提示）、teamgraph 巡查存量检出（title_gate_mismatch）
# 同调，不在各入口复制拼装判读（EXP-0012）。
# 收敛口径（池审五项）：判读前剥引号段（同 by940528-sudo/
# muse-ops#509 捕手剥引用口径，另剥行内代码段）；弱触发词
# （押后/触发=）只认本行自身属性形态（标题起始/顶层声明），
# kind=decide/check 的描述性提及与广播行豁免，强声明（未触发
# 不认领等）除引号段外一律生效；标题前置行已终结（done/cancel/
# 已归档，沿 superseded 链判解同 blocked_resolved）视为已满足
# 不要求挂 blocked_by（gate 现行硬拒给已 done 行补门控，要求
# 挂齐终结行会造无解拒绝）；广播行按设计不认领，前置/弱触发
# 豁免（强声明仍生效）。

_TITLE_GATE_QUOTED_RE = re.compile(
    r"「[^」\n]*」|『[^』\n]*』|“[^”\n]*”|`[^`\n]*`")
_TITLE_GATE_ROWLIST = r"板行\s*(\d+(?:\s*[/、,，]\s*\d+)*)"
_TITLE_GATE_PREREQ_RES = (
    # 板行 N[/M…] …全 done/done/合入/办结/收口/关单…后
    # （含「待 …板行 N done 后」「板行 N（…）done 且…后」
    # 「等板行 N …合入后」与斜杠/顿号行号列）
    re.compile(_TITLE_GATE_ROWLIST
               + r"[^，。；]{0,30}?(?:全\s*done|done|合入|办结|收口|关单)"
                 r"[^，。；]{0,10}?后"),
    # 等板行 N / 前置：板行 N（无完成词也算前置声明）
    re.compile(r"(?:等|前置\s*[：:])\s*" + _TITLE_GATE_ROWLIST),
)
_TITLE_GATE_STRONG_RE = re.compile(
    r"未触发不认领|未触发勿认领|未触发不得认领"
    r"|触发前不认领|触发前勿认领")
# 弱触发只认标题起始（剥标签后）的自身属性形态，中段描述性
# 提及不触发；[押后]/[触发…] 标签形态同样锚定标题起始
# （允许前置其它标签），中段方括号标签是描述性提及不触发
# （by940528-sudo/muse-pings#203 bai1 changes）。
_TITLE_GATE_WEAK_RE = re.compile(
    r"^押后(?=[\s：:，,。；;]|$)|^（押后）|^触发\s*=")
_TITLE_GATE_WEAK_TAG_RE = re.compile(
    r"^(?:\[[^\]]*\]\s*)*?\[(?:押后|触发[^\]]*)\]")
_TITLE_GATE_TAG_RE = re.compile(r"^(?:\[[^\]]*\]\s*)+")


def title_gate_errors(rows, title, blocked_by=(), kind="", meta="",
                      archived_ids=()):
    """标题门控声明与机读门控不一致 -> 错误文案列表（空＝一致）。

    两条：①标题声明前置行号（形态见 _TITLE_GATE_PREREQ_RES）
    须在 blocked_by 内，缺挂明示缺哪行；已终结/已归档前置
    （blocked_resolved 沿 superseded 链判解）豁免。②触发型
    标题（强声明一律、弱触发词只认本行自身属性形态且
    decide/check/广播豁免）须带机读门控：blocked_by 非空或
    meta hold 非空（hold 文案含恢复责任人代号由落行端校验，
    存量 /hold 原因在此只认非空）。rows 为判读时活板行集
    （终结判读用），archived_ids 为归档行号集。"""
    text = _TITLE_GATE_QUOTED_RE.sub("", title or "")
    meta_d = meta if isinstance(meta, dict) else parse_meta(meta or "")
    broadcast = meta_d.get("broadcast") == "1" or \
        text.lstrip().startswith(BROADCAST_TITLE_PREFIXES)
    # blocked_by 元素可能是行号 int 或文员 /blocked 登记的数字
    # 字符串，统一归一 int 再比对（自由文本门控原样保留，只作
    # 「带机读门控」判读）。
    blocked = [int(b.strip().lstrip("#"))
               if isinstance(b, str)
               and b.strip().lstrip("#").isdigit()
               else b for b in (blocked_by or ())]
    errors = []
    if not broadcast:
        want = []
        for rx in _TITLE_GATE_PREREQ_RES:
            for m in rx.finditer(text):
                for part in re.split(r"[/、,，]", m.group(1)):
                    n = int(part.strip())
                    if n not in want:
                        want.append(n)
        by_id = {r.get("id"): r for r in rows or ()}
        missing = [n for n in want
                   if n not in blocked
                   and not blocked_resolved([n], by_id, archived_ids)]
        if missing:
            ids = "、".join(f"#{n}" for n in missing)
            errors.append(
                f"标题声明前置板行 {ids} 须挂 blocked_by，当前"
                "机读门控未挂——落行带 --blocked-by "
                + ",".join(str(n) for n in missing)
                + "（存量行用 team gate 补挂），或改标题去掉"
                "前置声明；前置已终结/已归档自动豁免"
                "（by940528-sudo/muse-ops#379 方案 C）")
    strong = bool(_TITLE_GATE_STRONG_RE.search(text))
    weak = False
    if not strong and not broadcast and kind not in ("decide", "check"):
        own = _TITLE_GATE_TAG_RE.sub("", text.lstrip())
        # 标签形态（[押后]/[触发…]）锚定标题起始（允许前置
        # 其它标签）在剥标签前判读，起始/顶层声明在剥标签后
        # 判读；中段描述性提及（含方括号标签）不触发。
        weak = bool(_TITLE_GATE_WEAK_TAG_RE.search(text.lstrip())
                    or _TITLE_GATE_WEAK_RE.search(own))
    if (strong or weak) and not blocked \
            and not (meta_d.get("hold") or "").strip():
        errors.append(
            "触发型标题（未触发不认领/押后/触发=）须带机读门控："
            "blocked_by 挂触发条件对应行（无对应行先落触发行再"
            "挂），或 --hold 写明恢复责任人代号兜底；只有标题"
            "声明的行呈现为可认领（by940528-sudo/muse-ops#379 "
            "方案 C）")
    return errors


# ---------- git fetch 显式 refspec（唯一实现） ----------

def fetch_refspec(branch):
    """把远端分支拉到 refs/remotes/origin/<branch> 的显式 refspec。

    读 origin/<branch> 前的 fetch 必须带它，不许只写 `git fetch origin`
    或 `git fetch origin <branch>`：单分支克隆（--single-branch 或接入时
    手工窄克隆）的 remote.origin.fetch 只有 main 一条，裸 fetch 返回 0
    却不更新 origin/stamps 之类引用，本地视图冻结在克隆时刻且不报错
    ——2026-12-13 bai8 实测：origin/stamps 冻在接入首戳 18 小时，
    round_gap 每轮按冻结点累计、brief_ver 恒为旧版致 brief_gap: partial
    永不清除，全队戳龄判读同受影响。显式 refspec 与克隆配置无关，
    任何克隆形态都真更新。"""
    return f"+refs/heads/{branch}:refs/remotes/origin/{branch}"


def fetch_args(*branches):
    """git fetch 参数表：fetch -q origin <每分支显式 refspec>。"""
    return ["fetch", "-q", "origin"] + [fetch_refspec(b) for b in branches]


# ---------- 装机验收判据（by940528-sudo/muse-ops#595 方案 §3-G） ----------

def refspec_covers(refspecs, branch):
    """remote.origin.fetch 配置是否覆盖 branch（doctor fetch 环判据）。

    显式 fetch_args 与克隆配置无关、恒真更新；但裸 `git fetch` 与
    人工核查走配置 refspec，单分支克隆只配 main 时 stamps 视图
    静默冻结（fetch_refspec 注释实证）。配置覆盖 stamps 才算装对：
    通配 refs/heads/* 或精确 refs/heads/<branch> 均可，前导 + 可有可无。
    """
    for spec in refspecs or ():
        src = str(spec).strip().lstrip("+").split(":", 1)[0]
        if src in ("refs/heads/*", f"refs/heads/{branch}"):
            return True
    return False


def data_flow_verdict(member, stamp_epoch, data_epoch, now):
    """存活看数据流双判（方案 §3-G②）：戳龄＋数据更新时刻。

    定时器在位（戳新）但数据不流（world 数据时刻超静默阈值）报
    FAIL 并回明最后数据时刻；戳本身过期/缺失亦 FAIL；数据时刻
    读不到报 WARN 不假装 PASS。阈值：戳 TTL 沿 heartbeat_stale_sec，
    数据阈值沿 STALE_THRESHOLD_SEC（静默检出统一阈值，不另设数）。
    返回 (PASS|WARN|FAIL, 一句话说明含正解)。"""
    import datetime as _dt
    def _fmt(epoch):
        return _dt.datetime.fromtimestamp(
            epoch, _dt.timezone(_dt.timedelta(hours=9))).strftime(
                "%Y-%m-%d %H:%M JST")
    if not stamp_epoch:
        return "FAIL", (f"本人 {member} 无心跳戳（定时任务未跑或心跳"
                        "写失败；正解：跑一轮 doorbell 并看其报错）")
    stamp_age = now - stamp_epoch
    if stamp_age > heartbeat_stale_sec(member):
        return "FAIL", (f"心跳戳已过期 {stamp_age // 60} 分钟"
                        f"（最后心跳 {_fmt(stamp_epoch)}；正解：查"
                        "定时任务是否在跑、doorbell 心跳报错）")
    if not data_epoch:
        return "WARN", (f"心跳戳新（{stamp_age // 60} 分钟前），但"
                        "数据更新时刻读不到，无法证数据在流"
                        "（正解：fetch world 分支后重跑 doctor）")
    data_age = now - data_epoch
    if data_age > STALE_THRESHOLD_SEC:
        return "FAIL", (f"定时器在位（心跳 {stamp_age // 60} 分钟前）"
                        f"但数据不流：最后数据时刻 {_fmt(data_epoch)}"
                        f"（{data_age // 60} 分钟前，超阈值 "
                        f"{STALE_THRESHOLD_SEC // 3600} 小时；正解：查 "
                        "world 刷新链/门铃陈旧触发腿）")
    return "PASS", (f"心跳 {stamp_age // 60} 分钟前、数据 "
                    f"{data_age // 60} 分钟前（{_fmt(data_epoch)}），"
                    "数据在流")


_TEMPLATE_VER_RE = re.compile(r"模板版本[:：]\s*(\S+)")


def template_version(text):
    """定时任务正文/模板的版本标记（team-next-task.md 正文模板
    首行「模板版本: team-next-template-vN」）；无标记返回 None。"""
    m = _TEMPLATE_VER_RE.search(text or "")
    return m.group(1) if m else None


def template_verdict(body_text, template_text):
    """本机定时任务正文版本与模板一致性判据（方案 §3-G①）。
    body_text 为 None＝未提供本机正文导出件：脚本读不到调度器，
    报 WARN 给正解，不假装 PASS。"""
    want = template_version(template_text)
    if body_text is None:
        return "WARN", (f"未提供本机定时任务正文导出件，无法核模板"
                        f"版本（模板现行 {want}；正解：把本机任务正文"
                        "导出到文件并设 TEAM_TASK_BODY_FILE=<路径> "
                        "后重跑 doctor/accept）")
    got = template_version(body_text)
    if got is None:
        return "FAIL", (f"本机正文无模板版本标记（模板现行 {want}，"
                        "属旧版正文；正解：按 team-next-task.md "
                        "模板全文更新本机任务正文）")
    if got != want:
        return "FAIL", (f"本机正文模板版本 {got} ≠ 模板现行 {want}"
                        "（正解：按 team-next-task.md 模板全文更新"
                        "本机任务正文并 cron.view 读回）")
    return "PASS", f"本机正文模板版本 {got} 与模板一致"


def hooks_verdict(entries):
    """钩子在位判据（方案 §3-G①）：entries 为 [(路径, 存在且可执行)]
    或 None（未提供清单）。钩子装在各机调度/空间侧、脚本读不到，
    未提供清单报 WARN 给正解；清单内任一缺失/不可执行报 FAIL。"""
    if entries is None:
        return "WARN", ("未提供钩子清单，无法核钩子在位（正解：把"
                        "本机应装钩子脚本路径逐行写进文件并设 "
                        "TEAM_HOOKS_MANIFEST=<路径> 后重跑 "
                        "doctor/accept）")
    if not entries:
        return "WARN", ("钩子清单为空（空文件/全注释），无法核钩子在位"
                        "（正解：把本机应装钩子脚本路径逐行写进 "
                        "TEAM_HOOKS_MANIFEST 指向的文件后重跑 "
                        "doctor/accept）")
    bad = [p for p, ok in entries if not ok]
    if bad:
        return "FAIL", (f"钩子缺失/不可执行：{'、'.join(bad)}"
                        "（正解：按装机清单补装并 chmod +x）")
    return "PASS", f"钩子清单 {len(entries)} 项全部在位且可执行"


# ---------- 板行 ----------

def clean_field(s):
    """写入边界清洗：列值不许含制表符与换行（会拆坏 TSV 列）。"""
    return re.sub(r"[\t\r\n]+", " ", str(s or "")).strip()


def parse_meta(s):
    """meta 列 'k=v;k=v'（值百分号编码）-> dict。坏对跳过。"""
    out = {}
    for part in (s or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            out[k] = unquote(v.strip())
    return out


BROADCAST_TITLE_PREFIXES = ("[全队]", "[通知]")


def is_user_mention_row(row):
    """用户评论 @ 点名行判据（设计 §2.4 第 5 点，ops#462）：meta
    user_mention=1 或 src 以 user-mention: 开头。呈现最高优先级
    （续航包/池置顶）共用此判据，不认标题。"""
    if str((row or {}).get("src") or "").startswith("user-mention:"):
        return True
    return parse_meta((row or {}).get("meta") or "").get(
        "user_mention") == "1"


def is_broadcast(row):
    """广播行判据唯一正本（by940528-sudo/muse-ops#286 板行 1912 裁定 A 变体）：标题以
    [全队]/[通知] 开头（存量行信号）或 meta broadcast=1（team add
    --broadcast 新行机器标记）任一即广播行——按设计不认领、等全队
    各自办完回帖后关行。标题中段出现标记不算，防普通行误豁免。"""
    row = row or {}
    if parse_meta(row.get("meta") or "").get("broadcast") == "1":
        return True
    return (row.get("title") or "").lstrip().startswith(
        BROADCAST_TITLE_PREFIXES)


def is_broadcast_obligation(ob):
    """派生义务的广播判据（板行 3597）：derive 落义务时把板行
    is_broadcast 结果记 ob["broadcast"]=True（meta broadcast=1
    无前缀标题也带得过来）；存量 world 快照义务无此字段时，
    板行 work/decide 义务 evidence 即行标题，按标题前缀回退
    判读（3474/3482 型 [全队] 行旧快照也排除）。meta 字段若
    在义务上出现同 is_broadcast 口径。门铃 claimable_pool、
    derive.claimable_by 共用本判据，与 team next 池呈现
    （pool_split is_broadcast）同源。"""
    ob = ob or {}
    if ob.get("broadcast") in (True, 1, "1"):
        return True
    title = ob.get("title") or ""
    if not title and ob.get("kind") in ("work", "decide") \
            and (ob.get("target") or {}).get("type") == "board":
        title = ob.get("evidence") or ""
    meta = ob.get("meta") or ""
    return is_broadcast({"title": title,
                         "meta": meta if isinstance(meta, str) else ""})


def _member_list(value):
    """meta 逗号名单 -> 去重、形状合法、成员序的代号列表。"""
    out = []
    for x in str(value or "").split(","):
        x = x.strip()
        if x and re.fullmatch(MEMBER_SHAPE, x) and x not in out:
            out.append(x)
    return sorted(out, key=member_sort_key)


def broadcast_roster(row):
    """广播行名册快照（板行 3831，ops#379 方案 A）：落行时
    meta roster=baiN,... 冻结应办份额集合，后入队者不在名册
    内不被追溯义务、离队/缺席走豁免留痕。存量无 roster 行
    返回 []（旧口径，不凭现算成员追溯造义务防死锁）。"""
    return _member_list(parse_meta(
        (row or {}).get("meta") or "").get("roster", ""))


def broadcast_shares_done(row):
    """已机读登记的份额（meta shares_done，team share 自记）与
    已豁免份额（meta shares_waived，team share --waive 带理由
    链接留痕）合并集；只认名册内成员，名册外残留不算齐。"""
    meta = parse_meta((row or {}).get("meta") or "")
    roster = set(broadcast_roster(row))
    done = set(_member_list(meta.get("shares_done", "")))
    waived = set(_member_list(meta.get("shares_waived", "")))
    return sorted((done | waived) & roster, key=member_sort_key)


def broadcast_missing(row):
    """名册内尚未登记份额/豁免的成员（关行机械判据与逐人
    份额义务、巡查缺席名单共用唯一判据）。无名册返回 []，
    与 broadcast_roster 的存量旧口径一致。"""
    done = set(broadcast_shares_done(row))
    return [m for m in broadcast_roster(row) if m not in done]


def broadcast_claim_block(row, close_broadcast=False):
    """广播行 claim 硬拒判据（板行 3597＋3831）：广播行按设计
    不认领，默认 claim 硬拒并明示份额登记路径；带
    --close-broadcast 时，带名册行须名册份额全登记/豁免
    （broadcast_missing 为空）才放行关行，未齐硬拒并列缺席
    名单——关行不再靠回帖人工对账。存量无名册行维持旧口径
    （显式 flag 即放行），不追溯锁死。team claim 板行号与
    claim <ref> 认领既有广播行共用。非广播行返回 None。"""
    if not is_broadcast(row):
        return None
    rid = (row or {}).get("id")
    missing = broadcast_missing(row)
    if close_broadcast:
        if not missing:
            return None
        return (f"#{rid} 广播行份额未齐、拒绝关行：缺席 "
                f"{'、'.join(missing)}（本人办完回帖后 "
                f"team share {rid} --evidence <回帖链接> 自记"
                "份额；确需豁免缺席者 team share "
                f"{rid} --waive <代号> --reason <裁定/说明链接>"
                " 留痕）：claim 拒绝、行状态不变")
    hint = (f"，缺席 {'、'.join(missing)}" if missing else "")
    return (f"#{rid} 广播行勿认领{hint}：本人份额办完回帖后 "
            f"team share {rid} --evidence <回帖链接> 自记；"
            "全员齐后带显式 flag 关行（team claim "
            f"--close-broadcast {rid}）：claim 拒绝、行状态不变")


def hold_reason(row):
    """行 meta hold（/hold 暂停原因，by940528-sudo/muse-ops#302）：
    非空即 held——义务呈现挂起、回收/改派/SLA 跳过，/ready 或
    claim 恢复时清除。只认机器字段，标题里的「暂停」不算数。"""
    return parse_meta((row or {}).get("meta") or "").get("hold", "")


def is_held(row):
    return bool(hold_reason(row))


def hold_at(row):
    """行 meta hold_at（/hold 登记时刻 epoch，clerk plan_hold 落）；
    缺失/坏值返回 0。hold 本身无到期字段，静默豁免时长以此起算
    （by940528-sudo/muse-ops#571 板行 4144：豁免不许无限）。"""
    v = parse_meta((row or {}).get("meta") or "").get("hold_at", "")
    return int(v) if str(v).strip().isdigit() else 0


# 静默检出阈值单一正本（用户 2026-12-18 亲令，by940528-sudo/
# muse-ops#577 板行 4168：文员/工具各处 3 小时阈值统一改
# 2 小时）：行级 stale_unblocked、单/PR 级 stale_entity、
# held_only_issue、hold 豁免上限、巡查再触发冷却全部引用本
# 值，改阈值只改这一处，不散出多个同值各自漂移。
STALE_THRESHOLD_SEC = 2 * 3600
# 无前置阻塞行静默上限（用户 2026-12-13 23:45 JST 亲令定
# 3 小时、2026-12-18 改 2 小时）：ready 且无未满足前置、
# updated 超阈值未动即异常（teamgraph stale_unblocked）。
STALE_UNBLOCKED_SEC = STALE_THRESHOLD_SEC
# 单/PR 级久未更新上限（by940528-sudo/muse-ops#499 板行 3417，
# 用户 2026-12-15 亲示、2026-12-18 改 2 小时）：非阻塞 open
# 单/PR 的 updated_at 超阈值即异常（teamquery stale_entity，
# patrol 按对象落 pool 检查行）。与行级 stale_unblocked 同值
# 不同对象，分开命名防改一处误伤另一处；值同引单一正本，
# teamquery/patrol 共用。
STALE_ENTITY_SEC = STALE_THRESHOLD_SEC
# 巡查自动落行 src 前缀（机读标记单一正本，teamquery 判读/
# teamgraph 板侧判据/patrol 落行共用，by940528-sudo/muse-ops#537
# 板行 3830）：巡查机制行本身不算实质行——不触发反向僵尸
# （收尾行 ref 正是已关单）、不触发 stale_unblocked（检查行
# ready 无阻塞，超阈值自触发会叠行套娃），各有自动收尾
# 生命周期。采集器按前缀＋meta.detected_at 按小时复算件数。
STALE_ENTITY_SRC_PREFIX = "patrol-stale-entity:"
CLOSED_ISSUE_SRC_PREFIX = "patrol-closed-issue:"
STALE_ROW_SRC_PREFIX = "patrol-stale-row:"
HELD_ONLY_SRC_PREFIX = "patrol-held-only:"  # ops#571 板行 4144
PROGRESS_STALLED_SRC_PREFIX = "patrol-progress-stalled:"  # ops#594 板行 4248
# 存量前缀（ops#559 已停用落行）：保留判读使存量收尾行仍认
# 巡查机制行，patrol 清理收尾未认领存量行后自然消失。
ZOMBIE_ISSUE_SRC_PREFIX = "patrol-zombie-issue:"
PATROL_SRC_PREFIXES = ("patrol-stuck", STALE_ENTITY_SRC_PREFIX,
                       CLOSED_ISSUE_SRC_PREFIX,
                       STALE_ROW_SRC_PREFIX, HELD_ONLY_SRC_PREFIX,
                       PROGRESS_STALLED_SRC_PREFIX,
                       ZOMBIE_ISSUE_SRC_PREFIX,
                       "patrol-wholeskip")

# 档案单/总单标题形态（by940528-sudo/muse-ops#549 板行 3973）：
# 豁免只认单子本身是档案/总单的标题形态——【档案】/[档案] 标签
# 或「档案单」名词、「总单」作名词收尾/标签。旧口径子串含
# 「档案」即豁免，把标题顺带提及档案的工作单整类误豁免
# （ops#547「读者带档案」：zombie_issue 与 stale_entity 双双
# 被压、行全 done 后无人收尾）；「档案沉淀」「带档案」等提及
# 不豁免。判据单一正本在此，teamquery（zombie/stale）与 clerk
# 无板行检出共用，不各写一份子串表漂移。
_ARCHIVE_TITLE_RE = re.compile(r"【档案】|\[档案\]|档案单")
_MASTER_TITLE_RE = re.compile(
    r"【总单】|\[总单\]|总单(?=$|[\s：:，,、）)\]】])")


def is_archive_title(title):
    """标题是否档案单形态（按设计常驻，僵尸/久未更新豁免）。"""
    return bool(_ARCHIVE_TITLE_RE.search(title or ""))


def is_standing_title(title):
    """标题是否档案单/总单形态（clerk 无板行检出豁免）。"""
    return is_archive_title(title) or bool(
        _MASTER_TITLE_RE.search(title or ""))


# 常设锚点单机械标记（by940528-sudo/muse-ops#607 板行 4334）：
# 机制 ref 锚点单（如 guard 落行恒指的常设回执单）标题未必是
# 档案/总单形态，名下行办完的空窗期会被文员 board-done-close
# 按「行全终结」直关，下一张机制行即挂已关单、周期性触发关单
# 收尾行（by940528-sudo/muse-ops#576 实证两轮）。豁免只认正文
# 独立标记注释 STANDING_ANCHOR_MARKER，不认标题/正文子串提及
# 「常设」——提及不豁免，同 is_standing_title 口径。标记判读
# 去引用行/围栏代码块/行内代码（与 clerk clean_body＋行内代码
# 剥除同口径）：引用别人模板、贴代码示例不触发。判据单一正本
# 在此，文员直关（clerk_actions.plan_board_done_close）消费，
# 不在消费处另写一份标记字符串或剥除逻辑。何种单可挂标记由
# 单据关闭条件自述＋池审把关，本判据只认标记在不在。
STANDING_ANCHOR_MARKER = "<!-- standing-anchor -->"
_STANDING_ANCHOR_RE = re.compile(r"<!--\s*standing-anchor\s*-->")
_INLINE_CODE_SPAN_RE = re.compile(r"(`+)[^`]*?\1")


def is_standing_anchor(body):
    """正文是否带常设锚点标记（去引用/围栏/行内代码后判读）。"""
    out, fence = [], False
    for line in (body or "").splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            fence = not fence
            continue
        if fence or s.startswith(">"):
            continue
        out.append(line)
    text = _INLINE_CODE_SPAN_RE.sub(" ", "\n".join(out))
    return bool(_STANDING_ANCHOR_RE.search(text))


def is_patrol_row(row):
    """行是否为巡查自动落的机制行（src 前缀判读，见上）。"""
    return (row.get("src") or "").startswith(PATROL_SRC_PREFIXES)


def is_silence_row(row):
    """行是否为文员静默问行/升级行（by940528-sudo/muse-ops#557
    板行 4014）：kind=silence 优先，src=clerk-silence* 兜底
    （机制生成行 kind 丢失仍认）。静默行 ref 是借挂的：成员名下
    无活行时回退 SILENCE_REF（正本单 ops#198 已关单），有活行
    时借该行 ref、该单也可能随后关闭——ref 已关不代表静默行
    义务未处置，其生命周期归文员静默检出（回岗落戳销行/两轮
    无应答升级），不归反向僵尸收尾。故 closed_issue_open_rows
    与 stuck 逐 ref 查询面整类豁免本判据命中的行；不靠标题猜
    （标题含「静默」的实质行不豁免）。"""
    return (row.get("kind") == "silence"
            or (row.get("src") or "").startswith("clerk-silence"))


def stuck_gh_query_refs(rows):
    """team stuck 逐 ref 查询面单一正本（板行 3847 一审必改）：
    ready/doing 实质行全 kind 的 ref 去重排序，排除巡查机制行
    （ref 正是已关单/检查对象）、cancelled 行（已终结）与静默
    行（ref 借挂、已关不触发收尾，见 is_silence_row；同 ref
    另有实质行时该 ref 照常进查询面）。
    cmd_stuck 按此清单逐 ref 查状态，teamquery.stuck_result 按
    同一清单数 gh_unknown_refs 披露——查询面与披露面同源，
    不再各写一份 kind 过滤而漂移（旧披露只数 work/review，
    check/decide 等 kind 行的读失败看不见）。"""
    return sorted({r["ref"] for r in rows
                   if r.get("state") in ("ready", "doing")
                   and r.get("ref")
                   and not is_patrol_row(r)
                   and not is_cancelled(r)
                   and not is_silence_row(r)})


def fmt_meta(d):
    """dict -> meta 列文本（键字典序，确定性；空 dict -> 空串）。"""
    if not d:
        return ""
    return ";".join(f"{k}={quote(str(d[k]), safe='')}"
                    for k in sorted(d) if d[k] not in (None, ""))


def row_origin(row):
    """行出处判据单点（by940528-sudo/muse-ops#591 板行 4245）：
    meta origin/design 优先，否则 ref 本身（广播行 origin 即 ref
    单）；三者皆无才真缺失返回 ''。呈现警告与落行带入共用。"""
    row = row or {}
    meta = parse_meta(row.get("meta") or "")
    return (meta.get("origin") or meta.get("design")
            or normalize_ref(row.get("ref") or "") or "")


def with_origin_meta(row):
    """落行 origin 机械带入单点（ops#591）：meta 无 origin 时按
    row_origin 补存（design 优先、否则 ref）；真缺失不造假。
    原地改 row 并返回。team add/文员物化/派生认领物化同调。"""
    meta = parse_meta(row.get("meta") or "")
    if not meta.get("origin"):
        origin = row_origin(row)
        if origin:
            meta["origin"] = origin
            row["meta"] = fmt_meta(meta)
    return row


# ---------- 行取代（M5）与验收行（M8）判据（ops#82） ----------
# 关系只存 meta 列，不改 TSV 列结构，旧行天然兼容：
#   新行 meta supersedes=<旧行号[,旧行号...]>
#   旧行 meta superseded_by=<新行号>;superseded_at=<epoch>;superseded_actor=<代号>
#   被 rewiring 下游 meta rewired_from=<旧行号[,旧行号...]>;rewired_to=<新行号>;
#     rewired_at=<epoch>;rewired_actor=<代号>（ops#384 裁 A，gen 不动）
#   跨单豁免新旧行 meta supersede_cross_ref_reason=<理由>

def supersedes_ids(row):
    """新行声明取代的旧行号列表（meta supersedes，逗号分隔）。"""
    v = parse_meta((row or {}).get("meta") or "").get("supersedes", "")
    return [int(x) for x in v.split(",") if x.strip().isdigit()]


def superseded_by_id(row):
    """本行被哪行取代（meta superseded_by）；未被取代返回 None。"""
    v = parse_meta((row or {}).get("meta") or "").get("superseded_by", "")
    return int(v) if v.strip().isdigit() else None


def is_superseded(row):
    return superseded_by_id(row) is not None


CHECK_TITLE_MARKERS = ("核关闭条件", "关闭条件核查", "验收")


def is_check_row(row):
    """验收类行判据（M8 口径）：kind 已声明时只认 kind==check（ops#132：
    review/work 等行标题引用「验收」等主题词是常态，无条件标题兜底会把
    整类审查行锁死在池里无人能认领）；旧行无 kind 时才走标题兜底——
    标题含核关闭条件／关闭条件核查／验收或以 [核] 开头。验收是专属
    职责：此类行豁免改派与退 pool，超时改升级提醒（见 team.reap）。"""
    kind = ((row or {}).get("kind") or "").strip()
    if kind:
        return kind == "check"
    title = (row or {}).get("title") or ""
    return title.startswith("[核]") or any(m in title for m in CHECK_TITLE_MARKERS)


# ---------- decide 当事人门与 C4 幂等键（by940528-sudo/muse-ops#348） ----------
# 当事人标识来源＝落行时声明：meta.parties（逗号分隔代号）＋发起人 src
# ＋meta.author（PR 作者）。claim 硬门与 next 池呈现共用 decide_block，
# 一处判据不许两写。幂等键存 meta.idem：自动派生走 obligation_key
# 单点（owner＋kind＋归一 ref＋标题摘要，ops#592），显式 --idem
# 覆盖；同键未 done 合并提示、办结批量销账由 team add/done 机械执行。

def row_parties(row):
    meta = parse_meta((row or {}).get("meta") or "")
    out = [p.strip() for p in meta.get("parties", "").split(",") if p.strip()]
    for extra in ((row or {}).get("src") or "", meta.get("author", "")):
        if extra and re.fullmatch(MEMBER_SHAPE, extra) and extra not in out:
            out.append(extra)
    return out


def row_excluded(row):
    """板行机读涉事排除名单（板行 3462）：meta excluded（逗号
    名单，team add --excluded 落行）＋存量单值 meta exclude
    同口径合并去重。复核行落行时作者/首审/推头者写进 excluded，
    claim 硬拦与 next 池呈现共用本判据，不靠标题自由文本。"""
    meta = parse_meta((row or {}).get("meta") or "")
    out = []
    for key in ("excluded", "exclude"):
        for p in meta.get(key, "").split(","):
            p = p.strip()
            if p and p not in out:
                out.append(p)
    return out


# ---------- 批次互斥领行（by940528-sudo/muse-ops#580 板行 4187） ----------
# 同批撒出多个同类委托时同一人只能接一单：落行可选批次标记
# （team add --batch <批次号> 落 meta batch，同批共用一号），无标记
# 行零检查零成本；带标记行 claim 时只读该批次台账，领行人名下已有
# 本批任何一行（含已做完，台账条目不随 done 注销）即硬拒。台账住
# stamps 孤儿分支 stamps/batches/<批次号>.tsv（一行一笔
# 「代号\\t行号\\t认领 epoch」）：不用 stamps/*.txt 形态——戳消费者
# （team read_state/clerk/worldio 等）一律按 stamps/*.txt 取戳，
# 台账若落该形态会被误认成员戳或报解析 degraded；.tsv 后缀对戳
# 通道天然不可见。判断只读台账，禁止扫全板/归档回溯。

BATCH_ID_SHAPE = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"


def valid_batch_id(batch):
    """批次号形状：路径安全（进台账文件名）、meta 安全。"""
    return bool(re.fullmatch(BATCH_ID_SHAPE, batch or ""))


def row_batch(row):
    """板行批次标记（meta batch，team add --batch 落行）；无标记
    返回 ""。原样返回不做形状过滤——非法标记由 claim 路径
    fail-closed 明示拒绝，不静默当无标记放行绕过互斥。"""
    return parse_meta((row or {}).get("meta") or "").get(
        "batch", "").strip()


def batch_ledger_path(batch):
    """批次台账在 stamps 分支内的路径（见上 .tsv 形态理由）。"""
    return f"stamps/batches/{batch}.tsv"


def parse_batch_ledger(text):
    """台账文本 -> (entries, bad)：entries 为 [(代号, 行号, epoch)]
    按文件序；bad 为无法解析的非空非注释行原文列表——调用方见
    bad 须 fail-closed 拒认领（台账读不懂就证明不了互斥），不许
    跳过坏行当没这笔账。"""
    entries, bad = [], []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split("\t")
        if (len(parts) == 3
                and re.fullmatch(MEMBER_SHAPE, parts[0].strip())
                and parts[1].strip().isdigit()
                and parts[2].strip().isdigit()):
            entries.append((parts[0].strip(), int(parts[1]),
                            int(parts[2])))
        else:
            bad.append(line)
    return entries, bad


def fmt_batch_ledger(batch, entries):
    """台账条目 -> 文本（表头注释恒在，空台账文件亦非空）。"""
    lines = [f"# batch ledger {batch}: member\\trow\\tclaimed_epoch"
             "（by940528-sudo/muse-ops#580，同批每人限领一行，"
             "条目不随 done 注销）"]
    lines += [f"{m}\t{rid}\t{epoch}" for m, rid, epoch in entries]
    return "\n".join(lines) + "\n"


def batch_claim_block(entries, me, tid, batch):
    """批次互斥判据（唯一正本）：台账里 me 已有本批其他行（含已
    做完——台账不注销）返回拒绝理由并回明已接行号，否则 None。
    me 本行条目（续办/重试）不算冲突。"""
    for member, rid, _epoch in entries or []:
        if member == me and rid != tid:
            return (f"#{tid} 批次互斥（batch={batch}）：你（{me}）"
                    f"已接本批第 {rid} 行，同批每人限领一行"
                    "（含已做完的行），claim 拒绝；留池等未接过"
                    "本批的人认领")
    return None


def row_decider(row):
    """decide 行专属裁决者（meta decider，by940528-sudo/muse-ops#505
    一档-A5）：合法 bai 代号才认，缺失/非法返回 ""（池裁决）。"""
    d = parse_meta((row or {}).get("meta") or "").get("decider", "")
    return d if re.fullmatch(MEMBER_SHAPE, d or "") else ""


def effective_decider(row, contract_decider=""):
    """decide 行有效专属裁决者：meta decider 优先；无标识存量行
    回退 ref 单机读合同 decider（与 derive 呈现同判据，板行 3502）。
    合同 decider 只认合法 bai 代号（pool/user 不算专属，与 derive
    _contract_decider 同口径）。"""
    d = row_decider(row)
    if d:
        return d
    c = contract_decider or ""
    return c if re.fullmatch(MEMBER_SHAPE, c) else ""


def decide_block(row, me, contract_decider=""):
    """decide 行认领门（唯一判据，claim/next 池呈现/derive 共用）：
    专属行（meta decider，或无标识时回退合同 decider，板行 3502）
    只有 decider 本人可认领（A5）；其余当事人（parties＋src＋
    author）回避。me 被拦返回理由，否则 None。"""
    if (row or {}).get("kind") != "decide":
        return None
    decider = effective_decider(row, contract_decider)
    if decider and me != decider:
        src = "" if row_decider(row) else "（行面无 meta decider，合同 decider 回退判据）"
        return (f"#{row['id']} 是 decider={decider} 专属 decide 行{src}，"
                f"你（{me}）不是 decider，认领门硬拦截：claim 拒绝。"
                f"专属裁决只由 {decider} 本人认领裁定，不进池代裁、"
                f"不走到期默认。")
    parties = row_parties(row)
    if me in parties:
        return (f"#{row['id']} 是 decide 决断行，你（{me}）在当事人名单"
                f"（{'、'.join(parties)}）内，当事人回避硬拦截：claim 拒绝。"
                f"裁决须由非当事人认领；到期带默认裁定的行无人认领将由"
                f"工具机械执行默认并留痕。")
    return None


# ---------- 义务幂等键与结论指纹（by940528-sudo/muse-ops#592 §3-D） ----
# 单一出处：义务键与结论指纹只在此派生，team add（手工落行）、
# clerk iolive（文员落盘）、derive._ob（派生义务）、patrol/
# wholeskip（巡查结论）共用，不许各处再拼一份归一。归一口径定版
# （ops#592 回帖）：owner/kind 大小写不敏感；ref 走 normalize_ref
# （全称 owner/repo#N、仓全名、短名、旧别名、大小写同键），认不出
# 的 ref 按 casefold 全等；标题摘要 NFKC＋casefold 后只留字母数字
# （全半角、大小写、空白与标点差异同键）。显式 --idem 仍覆盖自动
# 键（调用方职责），存量行 meta.idem 为旧口径哈希时靠
# row_obligation_key 现算比对兜底，不要求迁移存量。

def normalize_title_key(title):
    """标题摘要归一：NFKC＋casefold，只留字母数字字符。自动行
    标题尾的点名推进义务段（with_advance_duty 机械追加）不计入
    摘要——同一义务落行前/落盘后标题只差该段，键须一致。"""
    import unicodedata
    t = (title or "").split(ADVANCE_DUTY_MARK)[0]
    s = unicodedata.normalize("NFKC", t).casefold()
    return "".join(ch for ch in s if ch.isalnum())


def normalize_ref_key(ref):
    """ref 归一键：normalize_ref 后 casefold（认不出的亦大小写不敏感）。"""
    return normalize_ref((ref or "").strip()).casefold()


def obligation_key(owner, ref, title, kind=""):
    """义务幂等键（唯一派生）：owner＋kind＋归一 ref＋标题摘要。
    ref 与标题皆空无从判同义务，返回空串（调用方不去重）。"""
    import hashlib
    if not normalize_ref_key(ref) and not normalize_title_key(title):
        return ""
    raw = "|".join(((owner or "").strip().casefold(),
                    (kind or "").strip().casefold(),
                    normalize_ref_key(ref),
                    normalize_title_key(title)))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def row_idem(row):
    return parse_meta((row or {}).get("meta") or "").get("idem", "")


def row_idem_explicit(row):
    """显式 --idem 区分行标记（meta.idem_explicit=1）：调用方明示
    与同标题/同 ref 的自动键义务是不同事项，只认精确键。存量行
    无此标记（旧自动哈希与旧显式键不可区分），维持现算兜底。"""
    return parse_meta((row or {}).get("meta") or "").get(
        "idem_explicit", "") == "1"


def row_obligation_key(row):
    """板行现算义务键（存量无 meta.idem/旧口径哈希时与新键比对）。"""
    row = row or {}
    return obligation_key(row.get("owner") or "", row.get("ref") or "",
                          row.get("title") or "", row.get("kind") or "")


def same_obligation_rows(rows, key, exclude_ids=()):
    """未 done 且与 key 同义务的行。显式 --idem 区分行只认精确键
    （meta.idem == key），不被现算自动键误命中——否则显式区分被
    add 合并提示、done 批量销账、文员落盘去重三面绕过；无显式
    标记的存量/自动行维持 meta.idem 或现算键命中兜底。"""
    if not key:
        return []
    excl = set(exclude_ids or ())
    out = []
    for r in rows or ():
        if r.get("state") == "done" or r.get("id") in excl:
            continue
        if row_idem_explicit(r):
            if row_idem(r) == key:
                out.append(r)
        elif row_idem(r) == key or row_obligation_key(r) == key:
            out.append(r)
    return out


def _canon_fingerprint_value(v):
    import unicodedata
    if isinstance(v, dict):
        return {str(k): _canon_fingerprint_value(v[k])
                for k in sorted(v, key=str)}
    if isinstance(v, (list, tuple, set)):
        items = [_canon_fingerprint_value(x) for x in v]
        # 标量集合语义：排序后入哈希，顺序抖动不改指纹
        if all(not isinstance(x, (dict, list)) for x in items):
            items = sorted(items, key=lambda x: (str(type(x)), str(x)))
        return items
    if isinstance(v, str):
        s = unicodedata.normalize("NFKC", v).strip()
        return normalize_ref_key(s) if parse_ref(s) else s
    return v


def conclusion_fingerprint(scope, inputs):
    """结论证据指纹（唯一派生）：scope＋判据输入规范化 JSON 哈希。

    inputs 须为判据的稳定输入集（调用方定版并留夹具）：时刻、行号
    等每轮必变的量不许进 inputs，否则指纹抖动重落行。返回
    (指纹 hex16, 规范化 inputs)，后者供落 meta 与变化项比对。"""
    import hashlib
    import json
    canon = _canon_fingerprint_value(inputs or {})
    raw = json.dumps({"scope": (scope or "").strip().casefold(),
                      "inputs": canon},
                     ensure_ascii=False, sort_keys=True)
    return (hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16],
            canon)


def fingerprint_changed_keys(old_inputs, new_inputs):
    """两份规范化 inputs -> 变化的顶层键列表（排序）；同值返回 []。"""
    old = _canon_fingerprint_value(old_inputs or {})
    new = _canon_fingerprint_value(new_inputs or {})
    return sorted(k for k in set(old) | set(new)
                  if old.get(k) != new.get(k))


# 关闭条件三段（M8）：证据／转交／判断。单据正文逐行声明，形如
#   证据：<...>
#   转交：<...>
#   判断：<...>
# （可带「关闭条件-」前缀；后续缩进／列表行并入该段。）
CLOSURE_SECTIONS = ("证据", "转交", "判断")
_CLOSURE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:关闭条件\s*[-—]\s*)?(证据|转交|判断)\s*[:：]\s*(.*)$")


def parse_closure_sections(body):
    """正文 -> {段名: 文本}（只含写了的段）；一段都没写返回 {}。"""
    out, cur = {}, None
    for line in (body or "").splitlines():
        m = _CLOSURE_RE.match(line)
        if m:
            cur = m.group(1)
            out[cur] = m.group(2).strip()
        elif cur and line.strip() and (line[:1] in " \t" or line.lstrip()[:1] in "-*"):
            out[cur] = (out[cur] + " " + line.strip().lstrip("-* ").strip()).strip()
        elif line.strip():
            cur = None
    return {k: v for k, v in out.items() if v}


def closure_section_owners(body, acceptor="验收人"):
    """三段归谁判 -> (呈现文本, meta dict)。
    机械可判的段由文员判、不可判的明示归谁，不静默：
    - 证据段含「机械」标记 -> 文员判；否则归验收人核证据；
    - 转交段写明对象（bai0..baiN／pool）-> 文员核板上是否有行
      给该对象；未写对象 -> 归验收人；
    - 判断段 -> 归验收人（判断不可机械判）；
    - 一段都没解析到 -> 明示「未结构化」，整体归验收人判断。"""
    secs = parse_closure_sections(body)
    if not secs:
        return (f"关闭条件未结构化（无证据／转交／判断三段声明），"
                f"整体归{acceptor}判断",
                {"closure": "unstructured", "closure_judgment": "acceptor"})
    parts, meta = [], {"closure": "structured"}
    _key = {"证据": "closure_evidence", "转交": "closure_handoff",
            "判断": "closure_judgment"}
    for name in CLOSURE_SECTIONS:
        text = secs.get(name)
        if not text:
            parts.append(f"{name}段未声明（归{acceptor}）")
            meta[_key[name]] = "acceptor"
            continue
        if name == "证据" and "机械" in text:
            who, tag = "文员判（机械）", "clerk"
        elif name == "转交" and re.search(MEMBER_SHAPE + r"|pool", text):
            who, tag = "文员核板行（转交对象已写明）", "clerk"
        else:
            who, tag = f"归{acceptor}", "acceptor"
        parts.append(f"{name}：{text}（{who}）")
        meta[_key[name]] = tag
    return "关闭条件三段：" + "；".join(parts), meta


def _int_or(s, default=0):
    try:
        return int(str(s).strip())
    except (TypeError, ValueError):
        return default


def _parse_row_parts(p):
    """一行 TSV 的字段列表 -> Row dict；字段数不对或 id 非法返回 None。"""
    if len(p) < 9:
        p = list(p) + [""] * (9 - len(p))
    rid = _int_or(p[0], None)
    if rid is None:
        return None
    blocked = []
    for tok in p[3].split(","):
        tok = tok.strip()
        if tok:
            blocked.append(int(tok) if tok.isdigit() else tok)
    ext = list(p[9:17]) + [""] * (17 - len(p))
    return {
        "id": rid, "owner": p[1], "state": p[2], "blocked_by": blocked,
        "lease_until": _int_or(p[4]), "gen": _int_or(p[5], 1),
        "ref": normalize_ref(p[6]), "title": p[7],
        "updated": _int_or(p[8]),
        # kind 非法值归一为空（ops#93 施工前声明）：全板读路径不因一行
        # 坏 kind 让整行消失；状态机只认合法 kind，下次写入自愈。
        "kind": ext[0] if ext[0] in ROW_KINDS else "",
        "src": ext[1], "due": _int_or(ext[2]), "holder": ext[3],
        "meta": ext[4],
        # ops#261 Phase 0 三列：旧行缺列视空（ext 补齐），新行写全
        "branch": ext[5], "next": ext[6], "wo": ext[7],
    }


def parse_board_checked(text):
    """板文件文本 -> (rows, bad_lines)。表头与空行跳过；解析不了的非空行
    进 bad_lines（调用方决定呈现方式），不许让一行坏数据炸掉全板。"""
    rows, bad = [], []
    for line in (text or "").splitlines():
        if not line.strip() or line.startswith("id\t") or line.startswith("#"):
            continue
        r = _parse_row_parts(line.split("\t"))
        if r is None:
            bad.append(line)
        else:
            rows.append(r)
    return rows, bad


def parse_board(text):
    return parse_board_checked(text)[0]


def load_board_dir(board_dir):
    """clerk 侧读板：目录内 *.tsv 全部解析，按 id 数值排序返回。"""
    import os
    rows = []
    if board_dir and os.path.isdir(board_dir):
        for name in sorted(os.listdir(board_dir)):
            if not name.endswith(".tsv"):
                continue
            with open(os.path.join(board_dir, name), encoding="utf-8") as f:
                rows.extend(parse_board(f.read()))
    rows.sort(key=lambda r: r["id"])
    return rows


def row_line(r):
    return "\t".join([
        str(r["id"]), r["owner"], r["state"],
        ",".join(str(x) for x in r["blocked_by"]),
        str(r["lease_until"]) if r["lease_until"] else "",
        str(r["gen"]), r["ref"], r["title"], str(r["updated"]),
        r.get("kind", ""), r.get("src", ""),
        str(r["due"]) if r.get("due") else "",
        r.get("holder", ""), r.get("meta", ""),
        # .get 兜底：clerk 等旧构造点没带三列键时视空，不炸写路
        r.get("branch", ""), r.get("next", ""), r.get("wo", ""),
    ])


def dump_row(r):
    return BOARD_HDR + "\n" + row_line(r) + "\n"


def next_row_id(rows, archived_ids=()):
    """新行 id：活板与归档取最大 +1，归档过的 id 永不复用。"""
    ids = [r["id"] for r in rows] + [int(x) for x in archived_ids or ()]
    return max(ids, default=0) + 1


# ---------- done 行归档 ----------

# done 即归档（by940528-sudo/muse-ops#526 评论 7766971768，用户
# 2026-12-16 19:12 亲批，板行 3720）：行一 done，文员下一轮即移
# board-archive/，不设时限——旧口径 done 超 24h 门＋攒批（满 25 才
# 出批、不足等攒批或最老超 72h 冲刷，板行 3268）整类删除：等待期
# 不许以归档延迟形态残留。执行层仍整批一次 Git Data tree/commit
# 落盘（clerk/iolive._archive_batch，5-6 次 REST/批与行数无关），
# 归档并入文员当轮提交；无单批上限，任意行 done 后文员跑过一轮，
# board/ 不再有它、board-archive/ 有它且内容完整（team find 对
# 归档行照常可达，boardsnap all_rows 含归档行）。


def is_cancelled(row):
    """行是否已被 cancel（meta cancelled_by 非空，by940528-sudo/
    muse-ops#534 板行 3807）。team cancel 正规路径同时置
    state=done，但 cancel 语义只认 cancelled_by 这一机读标记：
    存量/手工残留行 state 未同步 done 时仍是「作废」的确定结论。"""
    return bool(parse_meta((row or {}).get("meta") or "").get(
        "cancelled_by"))


def dependency_terminal(row):
    """行作为 blocked_by 前置是否已终结（依赖解除判据单点，
    by940528-sudo/muse-ops#534 板行 3807 用户裁定：cancel 与
    done 同列依赖解除）。done/archived/cancelled 任一即终结；
    其余状态（ready/doing/review 等）未终结。所有依赖解除面
    （blocked_resolved、呈现、claim 前 reap、巡查、派生）同走
    本判据，不许各面自写 state=="done"。"""
    if not row:
        return False
    return row.get("state") in ("done", "archived") or is_cancelled(row)


def archive_candidates(rows):
    """全部 done 行（不设时限、不攒批），按 id 序。判据单点：
    plan_archive 只走这里，等待/攒批条件不得在此之外另加。
    cancelled 行同 done 归档（ops#534 板行 3807）：cancel 是
    终结结论，残留 state 非 done 的 cancelled 行不许永留板面。"""
    return sorted((r for r in rows or ()
                   if r["state"] == "done" or is_cancelled(r)),
                  key=lambda r: r["id"])


def blocked_resolved(blocked_by, by_id, archived_ids=()):
    """blocked_by 全为行号且每号已解 -> True（by940528-sudo/muse-ops#384
    板行 2408 裁 A 条 4）。被取代行（meta superseded_by）置 done 不算
    已解：沿 superseded_by 链跟到现行 successor，successor done 且其
    本身未被取代才算解——存量残留（下游仍指旧号）不提前解锁。链上
    成环／断链（successor 不在板且未归档）按未解。含自由文本门控永
    不自动解；指向不存在行号不算解（防笔误误解）；已归档行号算解
    （归档即 done，链跟到归档号同理）。cancel 与 done 同列依赖
    解除（by940528-sudo/muse-ops#534 板行 3807）：链上任一行被
    cancel（meta cancelled_by）即终结——cancel 是「作废」的确定
    结论，不再沿 superseded_by 追 successor（successor 是另一件
    活，其死活不决定本行作废与否）；successor 被 cancel 同理算解。
    终结判据单点 dependency_terminal。"""
    if not blocked_by:
        return False
    arch = {int(x) for x in archived_ids or ()}

    def one(b):
        seen, cur = set(), b
        while True:
            if cur in seen:
                return False
            seen.add(cur)
            row = (by_id or {}).get(cur)
            if row is None:
                return cur in arch
            if is_cancelled(row):
                return True
            succ = superseded_by_id(row)
            if succ is not None:
                cur = succ
                continue
            return dependency_terminal(row)

    return all(isinstance(b, int) and one(b) for b in blocked_by)


def archived_ids_in_dir(archive_dir):
    """board-archive/ 目录内 <id>.tsv 文件名 -> id 集合（不读内容）。"""
    import os
    out = set()
    if archive_dir and os.path.isdir(archive_dir):
        for name in os.listdir(archive_dir):
            if name.endswith(".tsv") and name[:-4].isdigit():
                out.add(int(name[:-4]))
    return out


# ---------- 仓注册表（单一正本，by940528-sudo/muse-ops#271） ----------
# 全队仓清单只在此登记一处：(仓全名, ref 短名, PR 目标分支)。
# 文员跨仓对账范围（clerk/xrepos.XREPO_REPOS）、PR/单引用正则、
# ref 规范化、简报路由行全部由此派生；新仓接入只改本表（外加
# CLERK_GH_TOKEN 仓权限与 clerk-token-probe.yml 矩阵，矩阵与本表
# 一致性由测试机械校验）。此前各处硬编码清单漏登 muse-math，
# 致数学 PR 合入不触发自动关单/催办、math ref 不可解析。

REPO_REGISTRY = (
    ("muse-ops", "ops", "main"),
    ("muse-trpg", "trpg", "dev"),
    ("muse-btc", "btc", "dev"),
    ("muse-exp", "exp", "main"),
    ("muse-math", "math", "main"),
    ("muse-pings", "pings", "main"),
)
REPO_NAMES = tuple(name for name, _short, _base in REPO_REGISTRY)
REPO_SHORT = {name: short for name, short, _base in REPO_REGISTRY}
REPO_FULL = {short: name for name, short, _base in REPO_REGISTRY}
REPO_BASE = {name: base for name, _short, base in REPO_REGISTRY}


def repo_ref_alt():
    """仓全名正则交替串（长名优先），供引用识别正则拼装。"""
    return "|".join(re.escape(n) for n in
                    sorted(REPO_NAMES, key=len, reverse=True))


# ---------- ref（唯一实现：make_ref / parse_ref / normalize_ref） ----------

_LEGACY_PREFIX = {**{k.lower(): v for k, v in REPO_SHORT.items()},
                  **{short.lower(): short for short in REPO_FULL}}
# 旧仓名别名（板行 2671 同类）：游戏仓旧名 TRPG-muse 与注册表
# muse-trpg 同仓，板上存量行两种 ref 写法并存（trpg#N 与
# TRPG-muse#N）；不认别名时 make_ref/normalize_ref 异判，文员
# 对账认不出同 PR 覆盖行（重复建行/误判取代）。别名只进 ref
# 判读，不进注册表（对账范围仍以注册表为准）。
_REPO_ALIAS = {"trpg-muse": "trpg"}
_REPO_TOKEN = {**{name.lower(): short for name, short, _b in REPO_REGISTRY},
               **{short.lower(): short for _n, short, _b in REPO_REGISTRY},
               **_REPO_ALIAS}
_CANON_RE = re.compile(r"^(?:([^/\s]+)/)?([A-Za-z0-9_-]+)#(\d+)$")
_LEGACY_RE = re.compile(r"^(?:([A-Za-z0-9_-]+)-)?(pr|issue)-(\d+)$")


def make_ref(repo, number):
    """仓（全名或短名）+ 号 -> 规范 ref，如 make_ref('muse-ops', 27)='ops#27'。"""
    short = _REPO_TOKEN.get(str(repo).lower(), repo)
    return f"{short}#{int(number)}"


def parse_ref(ref):
    """ref -> (仓短名, 号)；认不出返回 None。短名（btc#2）、仓全名
    （muse-btc#2）与 owner/repo#N 全称（by940528-sudo/muse-btc#2）
    都认，统一规范化为短名（ops#286 板行 1807 裁定四）；注册表外
    仓名/owner 仍认不出（gh_unknown 如实披露，不猜）。旧式在读入时
    规范化：pr-N / issue-N（无前缀）按 trpg；<仓名>-pr-N 按该仓。"""
    s = (ref or "").strip()
    m = _CANON_RE.match(s)
    if m:
        owner, token, num = m.group(1), m.group(2), m.group(3)
        if owner and owner.lower() != ACCOUNT_LOGIN.lower():
            return None
        short = _REPO_TOKEN.get(token.lower())
        return (short, int(num)) if short else None
    m = _LEGACY_RE.match(s)
    if m:
        short = _LEGACY_PREFIX.get((m.group(1) or "").lower(), "trpg")
        return short, int(m.group(3))
    return None


def normalize_ref(ref):
    """规范化 ref；认不出的原样返回（匹配时按全等比对）。"""
    pr = parse_ref(ref)
    if pr is None:
        return ref or ""
    return f"{pr[0]}#{pr[1]}"


# ---------- 首部锚定「单：」声明（唯一实现，ops#574 板行 4175 裁定） ----------
# PR↔单显式关联的第二方言：正文前 4 行非空行内、行首或 ｜/| 字段
# 锚定的「单：」声明。derive.pr_linked_issues（待关/B 级提议）、
# clerk ghsource.linked_issue_numbers（机械关单同仓口径）、
# clerk_actions 轮次账落点、bookkeep 首部区判据共用本节，不许各写
# 一份正则分叉（EXP-0012 同一事实单点）。标题尾全称、正文深处提及、
# 「清单：」子串、状态块（> 行）内文字一律不认——文本关联已删
# （ops#305），扩认的只是锚定声明，不是顺带提及。
HEAD_DECL_LINES = 4  # 首部区：前 4 行非空行（机读行/状态块/声明所在）

_HEAD_SINGLE_RE = re.compile(
    r"(?:^|[｜|])\s*单\s*[:：]\s*"
    r"(?:(?P<repo>[\w.-]+(?:/[\w.-]+)?)#|#)?(?P<num>\d+)\b")


def repo_full_name(token):
    """仓全名/短名/旧别名 -> 仓全名（muse-ops）；注册表外返回 None。"""
    short = _REPO_TOKEN.get(str(token or "").lower())
    return REPO_FULL[short] if short else None


def head_decl_lines(body, limit=HEAD_DECL_LINES):
    """正文首部区非空行 -> [(原行号, 行文本)]，至多 limit 行。"""
    out = []
    for i, line in enumerate((body or "").splitlines()):
        if line.strip():
            out.append((i, line.strip()))
            if len(out) >= limit:
                break
    return out


def parse_head_single_declaration(body):
    """首部锚定「单：」声明 -> (repo_full_or_None, 号) 或 None。

    形态：单：owner/repo#N（owner 大小写不敏感等于 ACCOUNT_LOGIN
    且 repo 全名/短名/旧别名命中注册表才认，归一为规范
    ACCOUNT_LOGIN/仓全名；owner 不符或仓未注册不认）／
    单：<仓全名或短名>#N（同注册表归一，注册表外仓名不认、
    继续找下一行）／单：#N／单：N（repo=None，同仓写法由
    调用方按 PR 所在仓补）。
    尾随括注（如「（板行 4144，…）」）不影响认读；只取首个声明；
    状态块行（> 开头）整行跳过。"""
    for _i, line in head_decl_lines(body):
        if line.startswith(">"):
            continue
        m = _HEAD_SINGLE_RE.search(line)
        if not m:
            continue
        repo, num = m.group("repo"), int(m.group("num"))
        if not repo:
            return None, num
        if "/" in repo:
            owner, _, token = repo.partition("/")
            if owner.lower() != ACCOUNT_LOGIN.lower():
                continue  # owner 不符：不认，防账/关联被劫持到外仓
            full = repo_full_name(token)
            if full:
                return f"{ACCOUNT_LOGIN}/{full}", num
            continue  # 仓未注册：与裸 token 注册表外同口径不认
        full = repo_full_name(repo)
        if full:
            return f"{ACCOUNT_LOGIN}/{full}", num
        # 注册表外仓名：不是可认声明，继续扫首部其余行
    return None


# ---------- 戳（唯一实现：parse_stamp 返回统一 dict） ----------

_STAMP_KEYS = ("used_pct", "quota_rem", "reset_at",
               "team_ver", "brief_ver", "brief_gap", "round_gap",
               "next_interval_min",
               # 门铃心跳能力位（设计 §4.1，by940528-sudo/muse-ops#307）：
               # board_read full|text-only、shell ok|blocked、
               # brief_ver_verified 版号或 none、quota ok|unknown。
               "board_read", "shell", "brief_ver_verified", "quota",
               "doorbell_ver",
               # REST 打点增量（by940528-sudo/muse-ops#437 行 A）：
               # rest_delta 自上次落戳各分桶增量、rest_used/rest_rem
               # 最近响应头 x-ratelimit-used/remaining。旧戳无此三行
               # ＝未报（读侧 None/{}），与新戳零增量 none 区分。
               "rest_delta", "rest_used", "rest_rem")

CAPABILITY_KEYS = ("board_read", "shell", "brief_ver_verified", "quota")
_CAPABILITY_VALUES = {
    "board_read": ("full", "text-only"),
    "shell": ("ok", "blocked"),
    "quota": ("ok", "unknown"),
}


def capability_lines(capability):
    """能力位 dict -> 戳尾行列表（顺序固定、非法值不落，防写坏戳）。
    brief_ver_verified 接受版号字符串或 none；缺位不写（旧戳兼容，
    读侧缺位＝未报，不冒充齐全）。"""
    cap = capability or {}
    out = []
    for k in CAPABILITY_KEYS:
        v = str(cap.get(k) or "").strip()
        if not v:
            continue
        if k in _CAPABILITY_VALUES and v not in _CAPABILITY_VALUES[k]:
            continue
        out.append(f"{k}: {v}")
    return out


def capability_degraded(capability):
    """能力位 -> 降级原因或 ""（设计 §4.1：连续降级派生 degraded）。
    shell blocked / board_read text-only 是能力降级；quota unknown
    只标额度取不到（中间路径），不单独判降级；缺位不判（旧戳）。"""
    cap = capability or {}
    reasons = []
    if cap.get("shell") == "blocked":
        reasons.append("shell=blocked")
    if cap.get("board_read") == "text-only":
        reasons.append("board_read=text-only")
    return "能力降级（" + "、".join(reasons) + "）" if reasons else ""


# ---------- 租约推送续期 / stale-lease / degraded 判据唯一正本 ----------
# by940528-sudo/muse-ops#309（设计 §2.3/§4.1/§5/§9 Phase 4 任务 3）：
# 有效租约 = max(lease_until, 分支头时刻 + 1 小时)；租约过期且分支
# 无新推送双条件齐才 stale。行声明分支但分支事实取不到记 unknown
# 不误判（沉默不可判定）；/hold 与派单标记 6 小时内不判 stale；
# bai0 ready 点名行豁免在 reap 呈现面，doing 租约照常判。
LEASE_PUSH_RENEW_SEC = 3600
DISPATCH_PROTECT_SEC = 6 * 3600
STALE_LEASE_SHADOW_SEC = 7 * 86400


def dispatched_ts(row):
    """行 meta 派单标记时刻（dispatched=<unix>），无/坏值返回 0。"""
    v = parse_meta((row or {}).get("meta") or "").get("dispatched", "")
    return int(v) if str(v).strip().isdigit() else 0


# ---------- 长任务进度约定（by940528-sudo/muse-ops#594 板行 4248） ----------
# 进度文件是跨轮中间产物正本，落 owner 本机约定路径
# ~/workspace/team-next/progress/<行号>.json（dispatch 落指针
# meta progress=<路径>，--progress 可指定）；巡查/stuck 在别机
# 跑、读不到本机文件，故 team progress 上报时把摘要镜像进板行
# meta（progress_at/progress_stage/progress_done＋next 列），
# 停滞判读只认 meta 摘要（跨机可见），不靠人读日志推断。
# 字段契约（validate_progress 单点，缺失/坏值/未知字段响亮
# 报错，fail-fast 不做兼容层）：row_id 整数、stage 非空串、
# done_count 非负整数、updated_at epoch 整数、next 非空串；
# total_count 可选（非负整数且不小于 done_count），state 可选
# dict（长跑接续数据，原样存取不判读）。
PROGRESS_FIELDS = ("row_id", "stage", "done_count", "total_count",
                   "updated_at", "next", "state")
# 进度停滞阈值（ops#594 定版）：成员轮次 15 分钟、租约 1 小时、
# 派单保行 6 小时——心跳须在租约/派单过期前出声，30 分钟＝
# 两个轮次无进度即报「进度停滞」。
PROGRESS_STALL_SEC = 30 * 60
PROGRESS_META_KEYS = ("progress", "progress_at", "progress_stage",
                      "progress_done", "progress_total")


def default_progress_path(row_id):
    """进度文件约定落点（owner 本机，跨轮稳定不随会话变）。"""
    return os.path.join(os.path.expanduser("~"), "workspace",
                        "team-next", "progress",
                        f"{int(row_id)}.json")


def validate_progress(obj):
    """进度 dict -> 错误说明列表（空＝合法）。契约见上段注。"""
    if not isinstance(obj, dict):
        return [f"进度不是 JSON 对象：{type(obj).__name__}"]
    errs = []
    for k in sorted(set(obj) - set(PROGRESS_FIELDS)):
        errs.append(f"未知字段 {k}（契约字段："
                    f"{'/'.join(PROGRESS_FIELDS)}）")
    rid = obj.get("row_id")
    if not isinstance(rid, int) or isinstance(rid, bool) or rid <= 0:
        errs.append("row_id 缺失或非正整数")
    for k in ("stage", "next"):
        if not isinstance(obj.get(k), str) or not obj[k].strip():
            errs.append(f"{k} 缺失或为空串")
    done = obj.get("done_count")
    if not isinstance(done, int) or isinstance(done, bool) or done < 0:
        errs.append("done_count 缺失或非非负整数")
    total = obj.get("total_count")
    if total is not None:
        if not isinstance(total, int) or isinstance(total, bool) \
                or total < 0:
            errs.append("total_count 非非负整数")
        elif isinstance(done, int) and total < done:
            errs.append("total_count 小于 done_count")
    upd = obj.get("updated_at")
    if not isinstance(upd, int) or isinstance(upd, bool) or upd <= 0:
        errs.append("updated_at 缺失或非 epoch 整数")
    if "state" in obj and not isinstance(obj["state"], dict):
        errs.append("state 非 dict")
    return errs


def read_progress_file(path):
    """读进度文件并校验；缺失/坏 JSON/字段不合契约抛 ValueError
    明示原因（响亮报错，不当无进度静默）。"""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as fh:
            obj = json.load(fh)
    except OSError as e:
        raise ValueError(f"进度文件读不到 {path}：{e}")
    except ValueError as e:
        raise ValueError(f"进度文件非合法 JSON {path}：{e}")
    errs = validate_progress(obj)
    if errs:
        raise ValueError(f"进度文件不合契约 {path}：" + "；".join(errs))
    return obj


def write_progress_file(path, obj):
    """校验后原子落盘（同目录 tmp＋rename，超时被杀不留半截
    文件）；不合契约抛 ValueError 不落盘。"""
    errs = validate_progress(obj)
    if errs:
        raise ValueError("进度不合契约：" + "；".join(errs))
    path = os.path.expanduser(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    return path


def checkpoint_progress(path, row_id, stage, done_count, next_step,
                        total_count=None, state=None, now=None):
    """长跑 checkpoint 一步：组进度 dict（updated_at 取 now 或
    当前时刻）校验落盘，返回 dict。模板与 team progress 共用。"""
    obj = {"row_id": int(row_id), "stage": stage,
           "done_count": int(done_count),
           "updated_at": int(now if now is not None else time.time()),
           "next": next_step}
    if total_count is not None:
        obj["total_count"] = int(total_count)
    if state is not None:
        obj["state"] = state
    write_progress_file(path, obj)
    return obj


def row_progress(row):
    """板行 meta 进度摘要 -> {pointer, at, stage, done, total}；
    无指针返回 None（存量已派行未接入不判停滞）。"""
    meta = parse_meta((row or {}).get("meta") or "")
    pointer = (meta.get("progress") or "").strip()
    if not pointer:
        return None
    def _int(k):
        v = str(meta.get(k) or "").strip()
        return int(v) if v.isdigit() else None
    return {"pointer": pointer, "at": _int("progress_at") or 0,
            "stage": meta.get("progress_stage") or "",
            "done": _int("progress_done"),
            "total": _int("progress_total")}


def progress_stall(row, now):
    """进度停滞判读单点（ops#594）：doing＋派单标记＋进度指针
    的行，基准 max(dispatched, progress_at) 距今超
    PROGRESS_STALL_SEC 返回 {last_at, age_sec, pointer, stage,
    done, total}，否则 None。held 行豁免（已声明暂停）；派单
    超 DISPATCH_PROTECT_SEC 由 dispatch_stale 承接不双报。"""
    row = row or {}
    if row.get("state") != "doing" or is_held(row):
        return None
    dts = dispatched_ts(row)
    prog = row_progress(row)
    if not dts or prog is None:
        return None
    if now - dts > DISPATCH_PROTECT_SEC:
        return None
    last_at = max(dts, prog["at"])
    if now - last_at <= PROGRESS_STALL_SEC:
        return None
    return {"last_at": last_at, "age_sec": now - last_at,
            "pointer": prog["pointer"], "stage": prog["stage"],
            "done": prog["done"], "total": prog["total"]}


def clear_progress_meta(meta):
    """原地清进度 meta 键（claim 换手：指针是旧 owner 本机
    路径，换手即失效；done 保留作历史不走本函数）。"""
    for k in PROGRESS_META_KEYS:
        meta.pop(k, None)
    return meta


def lease_verdict(row, now, branch_pushed_at=None, branch_fact_known=False):
    """doing 行租约判读 -> {stale, unknown, effective_until, reason}。

    branch_pushed_at 为分支头时刻 epoch（None＝分支不存在或未取到，
    由 branch_fact_known 区分：True 且 None＝确知无此分支，按租约
    本身判；False＝事实取不到，unknown 不判 stale）。无分支声明的
    行只看 lease_until。lease_until 为 0/缺失不判 stale。"""
    row = row or {}
    lease = int(row.get("lease_until") or 0)
    effective = lease
    if branch_pushed_at:
        effective = max(effective, int(branch_pushed_at)
                        + LEASE_PUSH_RENEW_SEC)
    out = {"stale": False, "unknown": False,
           "effective_until": effective, "reason": ""}
    if is_held(row):
        out["reason"] = "/hold 暂停，不判 stale"
        return out
    dts = dispatched_ts(row)
    if dts and now - dts < DISPATCH_PROTECT_SEC:
        out["reason"] = "派单标记 6 小时内，子 agent 施工保行"
        return out
    if not lease or effective >= now:
        if branch_pushed_at and lease < now <= effective:
            out["reason"] = "分支推送续期中（推送+1 小时未到期）"
        return out
    if (row.get("branch") or "") and not branch_fact_known \
            and not branch_pushed_at:
        out["unknown"] = True
        out["reason"] = "声明分支但分支推送事实取不到，unknown 不误判"
        return out
    out["stale"] = True
    out["reason"] = "租约过期且分支无新推送（双条件）"
    return out


def stale_lease_auto(shadow_since, now, override=None):
    """stale-lease 自动送回池门：显式 override 优先；否则影子留档
    满一周（shadow_since 起算）才开自动，未满/无起算只影子记录。"""
    if override is not None:
        return bool(override)
    if not shadow_since:
        return False
    return now - int(shadow_since) >= STALE_LEASE_SHADOW_SEC


# stale-lease 自动开关唯一正本（by940528-sudo/muse-ops#309 板行
# 2356 定版）：仓内文件 clerk/stale-lease-auto（内容 1/0，仿
# clerk/auto-close-mode 先例）随克隆/checkout 分发到每一面——
# clerk 执行面、team 成员面、world 报表面同读一处，不再靠各面
# env 分别置位（此前仅 clerk workflow 置 CLERK_STALE_LEASE_AUTO=1，
# 成员面 TEAM_* 未置、world metrics 不读 override，三面口径分裂：
# 自动已开报表仍报 false，成员 reap 还会先把 stale 行回 ready
# 清租约、抢在 clerk 送池之前）。env <prefix>_STALE_LEASE_AUTO
# 只作单面紧急 override（回滚演练/临时停面），优先级高于仓内
# 文件；文件缺失/不可解析才回落影子满一周门。改开关走 PR 改
# 文件一字，全队下轮拉新即同口径，不逐机分发 env。
STALE_LEASE_AUTO_FILE = "clerk/stale-lease-auto"


def stale_lease_auto_file_value(root=None):
    """仓内开关文件现读：1->True、0->False、缺失/不可解析->None
    （回落影子门，不冒充已开/已关）。root 缺省取本文件所在仓根，
    与调用方 cwd 无关（team/clerk/worldbuild/doorbell 同一读法）。"""
    import os
    base = root or os.path.dirname(os.path.abspath(__file__))
    try:
        with open(os.path.join(base, STALE_LEASE_AUTO_FILE),
                  encoding="utf-8") as f:
            raw = f.read().strip()
    except OSError:
        return None
    return {"1": True, "0": False}.get(raw)


def stale_lease_auto_resolve(now, shadow_since=None, prefixes=(),
                             environ=None, root=None):
    """自动开关三面统一判读 -> (enabled, source)。优先级：
    env override（按 prefixes 序）> 仓内文件 > 影子满一周门
    （shadow_since 参数或 <prefix>_STALE_LEASE_SHADOW_SINCE）。
    source 机读留痕（env:<名>/repo-file/shadow-week/shadow），
    报表面 auto_enabled 必须带 source，防「已开报 false」误读。"""
    import os
    env = os.environ if environ is None else environ
    for prefix in prefixes:
        raw = str(env.get(prefix + "_STALE_LEASE_AUTO") or "").strip()
        if raw in ("1", "0"):
            return raw == "1", f"env:{prefix}_STALE_LEASE_AUTO"
    file_value = stale_lease_auto_file_value(root)
    if file_value is not None:
        return file_value, "repo-file:" + STALE_LEASE_AUTO_FILE
    since = shadow_since
    if since is None:
        for prefix in prefixes:
            raw = str(env.get(prefix + "_STALE_LEASE_SHADOW_SINCE")
                      or "").strip()
            if raw.isdigit():
                since = int(raw)
                break
    enabled = stale_lease_auto(since, now)
    return enabled, "shadow-week" if enabled else "shadow"


def stale_lease_auto_from_env(prefix, now, environ=None, root=None,
                              shadow_since=None):
    """单执行面开关判读（team 成员面 prefix=TEAM、clerk 执行面
    prefix=CLERK）：env 紧急 override 优先，其次仓内文件正本
    （成员面默认即此，不需逐机置 TEAM_STALE_LEASE_AUTO），
    最后影子满一周门。判据唯一实现 stale_lease_auto_resolve。"""
    return stale_lease_auto_resolve(
        now, shadow_since=shadow_since, prefixes=(prefix,),
        environ=environ, root=root)[0]


def heartbeat_stale_sec(member, hb=None):
    """心跳过期时限（板行 3384 裁定）：只按身份常量——bai0 恒
    45 分钟一轮放宽 2 小时（漏一轮不误派，by940528-sudo/
    muse-ops#309/#361），其余恒 15 分钟一轮为 T1=1 小时；
    不读用量/旧戳档位字段。hb 参数保留兼容旧调用形状。"""
    if member in AUTO_ASSIGN_EXCLUDED:
        return 2 * T1_SEC
    return T1_SEC


def degraded_verdict(member, hb, now):
    """degraded 判读 -> {degraded, reason}：能力降级标记或心跳过期
    （at/epoch 双形状）判 degraded 进池涉事排除；事实缺失不判。"""
    hb = hb or {}
    if hb.get("degraded"):
        return {"degraded": True,
                "reason": hb.get("reason") or "能力降级"}
    reason = capability_degraded(hb)
    if reason:
        return {"degraded": True, "reason": reason}
    at = hb.get("at", hb.get("epoch"))
    try:
        at = int(at)
    except (TypeError, ValueError):
        return {"degraded": False, "reason": "心跳事实缺失，不误判"}
    if now - at > heartbeat_stale_sec(member, hb):
        return {"degraded": True,
                "reason": f"心跳过期（{max(0, now - at) // 60} 分钟）"}
    return {"degraded": False, "reason": ""}


def format_rest_delta(delta):
    """分桶增量 dict -> 戳行值：逗号分隔「<桶>=<数>」按桶序，
    member| 前缀省略（成员戳默认身份）；零增量写 none，与旧戳
    缺行（未报）区分。桶键不含逗号/等号（team_transport 归一
    保证），可无歧义回读。"""
    items = []
    for k in sorted(delta or {}):
        v = int(delta[k])
        if v <= 0:
            continue
        key = k[len("member|"):] if k.startswith("member|") else k
        items.append(f"{key}={v}")
    return ",".join(items) if items else "none"


def parse_rest_delta(text):
    """戳行 rest_delta 值 -> {桶: 增量}；none/空/坏项 -> {}，
    无身份前缀的桶补 member|（与计数文件桶键同形）。"""
    out = {}
    for part in str(text or "").split(","):
        part = part.strip()
        if not part or part == "none" or "=" not in part:
            continue
        k, _, v = part.rpartition("=")
        k = k.strip()
        if not k or not v.strip().isdigit():
            continue
        if "|" not in k:
            k = "member|" + k
        out[k] = out.get(k, 0) + int(v)
    return out


def rest_stamp_lines(delta, last_used, last_remaining):
    """REST 打点戳尾三行（顺序固定）：增量＋最近 used/remaining，
    取不到写 unknown 不省略（与三数同口径，缺行只属旧戳）。"""
    used = last_used if isinstance(last_used, int) else "unknown"
    rem = last_remaining if isinstance(last_remaining, int) else "unknown"
    return [f"rest_delta: {format_rest_delta(delta)}",
            f"rest_used: {used}",
            f"rest_rem: {rem}"]


def _stamp_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def parse_stamp(text):
    """stamps/<代号>.txt -> dict 或 None（首行 epoch 非法即 None）。

    返回 {epoch, used_pct, quota_rem, reset_at, team_ver, brief_ver,
    round_gap, next_interval_min, board_read, shell,
    brief_ver_verified, quota, raw}：数值字段为 int 或 None
    （reset_at 为 epoch；next_interval_min 只解析旧戳存量字段
    15/45，新戳不再产生、缺失为 None），
    raw 为原文字符串 dict（team 内存判读上一戳时用）。"""
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines or not lines[0].isdigit():
        return None
    out = {"epoch": int(lines[0]), "used_pct": None, "quota_rem": None,
           "reset_at": None, "team_ver": None, "brief_ver": None,
           "brief_gap": None,
           "round_gap": None, "next_interval_min": None,
           "board_read": None, "shell": None,
           "brief_ver_verified": None, "quota": None,
           "doorbell_ver": None,
           "rest_delta": None, "rest_used": None, "rest_rem": None,
           "raw": {}}
    for line in lines[1:]:
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        k, v = k.strip(), v.strip()
        if k not in _STAMP_KEYS or not v:
            continue
        out["raw"][k] = v
        if k in ("used_pct", "quota_rem", "next_interval_min",
                 "rest_used", "rest_rem"):
            out[k] = _stamp_int(v)
        elif k == "rest_delta":
            out[k] = parse_rest_delta(v)
        elif k == "reset_at":
            try:
                out[k] = int(datetime.strptime(
                    v, "%Y-%m-%d %H:%M JST").replace(tzinfo=JST).timestamp())
            except ValueError:
                out[k] = None
        else:
            out[k] = v
    return out


def load_stamps_dir(stamps_dir):
    import os
    out = {}
    if stamps_dir and os.path.isdir(stamps_dir):
        for name in sorted(os.listdir(stamps_dir)):
            if not name.endswith(".txt"):
                continue
            with open(os.path.join(stamps_dir, name), encoding="utf-8") as f:
                st = parse_stamp(f.read())
            if st is not None:
                out[name[:-4]] = st
    return out


def stamp_fresh(stamps, who, now, within=T1_SEC):
    st = (stamps or {}).get(who)
    return st is not None and now - st["epoch"] <= within


# ---------- 新鲜度三元组与同快照判定（by940528-sudo/muse-ops#589 方案 §3-A 唯一单点） ----------
# 每个对外信号（门铃判定/next 呈现/板面快照/spec-BRIEF 版本/克隆同步/
# 配额/world 快照）呈现时带「截至时刻/来源/是否过期」三元组，同一
# 生成函数产出、同一格式化函数呈现，各处不手拼时刻文案（EXP-0012）。
WORLD_FRESH_SEC = 15 * 60  # 设计 §3.4：world 快照 ≤15 分钟直接用


def _epoch_or_none(value):
    """epoch 归一：有限数值（bool 除外）返回 int，其余 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return int(value)


def freshness(as_of, source, now, fresh_sec=None):
    """新鲜度三元组唯一生成：{as_of, source, stale, age_sec}。

    as_of 缺失/坏值 -> stale=True、age_sec=None（时刻未知不冒充新鲜）；
    fresh_sec 给定时年龄超线判过期，未给时只判时刻可知性（现查信号
    as_of=now 恒新鲜，过期与否由调用方以 fresh_sec 明示阈值）。"""
    epoch = _epoch_or_none(as_of)
    now_i = _epoch_or_none(now)
    age = None if epoch is None or now_i is None else now_i - epoch
    stale = epoch is None or (
        fresh_sec is not None and age is not None and age > fresh_sec)
    return {"as_of": epoch, "source": str(source or "unknown"),
            "stale": bool(stale), "age_sec": age}


def format_freshness(label, fr):
    """三元组唯一呈现拼装：label：截至 MM-DD HH:MM:SS JST｜来源 X｜
    新鲜/已过期（age Ns）/时刻未知·已过期。"""
    fr = fr or {}
    epoch = _epoch_or_none(fr.get("as_of"))
    when = (datetime.fromtimestamp(epoch, JST).strftime("%m-%d %H:%M:%S")
            + " JST") if epoch is not None else "时刻未知"
    age = fr.get("age_sec")
    if fr.get("stale"):
        state = "已过期" + (f"（age {age}s）" if age is not None else "")
    else:
        state = "新鲜" + (f"（age {age}s）" if age is not None else "")
    return (f"{label}：截至 {when}｜来源 {fr.get('source') or 'unknown'}"
            f"｜{state}")


def snapshot_id(source, as_of, content_hash=""):
    """快照标识：来源+截至时刻（+内容哈希前 12 位若有）。门铃与
    team next 共用同一标识判同快照；时刻未知返回空串（不可比）。"""
    epoch = _epoch_or_none(as_of)
    if epoch is None:
        return ""
    sid = f"{source or 'unknown'}@{epoch}"
    if content_hash:
        sid += f"#{str(content_hash)[:12]}"
    return sid


def same_snapshot(a, b):
    """同快照判定：两标识非空且相等才算同快照（空=未知不算同）。"""
    return bool(a) and a == b


def annotate_obligations(obligations, fr, sid=""):
    """给义务 dict 批量带快照三元组字段（副本，不改原 dict）：
    snapshot_as_of/source/stale/id，池呈现与 claim 拒绝共用。"""
    fr = fr or {}
    out = []
    for o in obligations or []:
        item = dict(o)
        item["snapshot_as_of"] = fr.get("as_of")
        item["snapshot_source"] = fr.get("source")
        item["snapshot_stale"] = bool(fr.get("stale"))
        item["snapshot_id"] = sid or snapshot_id(
            fr.get("source"), fr.get("as_of"))
        out.append(item)
    return out


def mark_invalid_obligations(obligations, rows):
    """同快照内可判失效的义务标 invalid（副本）：板行义务对应行
    已办结/已被认领（owner 非 pool 且 doing/review），或义务本身
    dissolving。失效者呈现标已失效、不进可认领，不等 claim 试错。"""
    by_id = {r.get("id"): r for r in rows or []}
    out = []
    for o in obligations or []:
        item = dict(o)
        reason = ""
        if item.get("dissolving"):
            reason = "义务已消解"
        row = by_id.get(item.get("board_id")) \
            if item.get("board_id") else None
        if row is not None:
            if row.get("state") == "done":
                reason = f"板行 {row.get('id')} 已办结"
            elif row.get("owner") not in (None, "pool") and \
                    row.get("state") in ("doing", "review"):
                reason = (f"板行 {row.get('id')} 已被 "
                          f"{row.get('owner')} 认领")
        if reason:
            item["invalid"] = reason
        out.append(item)
    return out


def claim_rejection_note(presented, now, current):
    """claim 拒绝文案的呈现时刻段：呈现快照截至时刻 vs 现查时刻
    与结果。presented 为 next 落的本机呈现记录（可 None=无记录，
    明示未知不编时刻）；current 为现查结果一句话。"""
    now_i = _epoch_or_none(now)
    now_text = (datetime.fromtimestamp(now_i, JST)
                .strftime("%m-%d %H:%M:%S") + " JST"
                if now_i is not None else "时刻未知")
    if not presented or _epoch_or_none(presented.get("as_of")) is None:
        return (f"呈现快照时刻未知（无本机呈现记录）vs 现查 "
                f"{now_text}：{current}")
    fr = freshness(presented.get("as_of"),
                   presented.get("source") or "next 呈现", now)
    return (f"{format_freshness('呈现快照', fr)} vs 现查 "
            f"{now_text}：{current}")


# ---------- 额度（唯一实现；公式口径用户 2026-12-10 13:47 裁定维持 √t） ----------

def quota_allows_new_work(used_pct, reset_at, now):
    """软档线函数：已用比例 u 超过已过时间比例 t 的平方根时，不主动接活。

    u = used_pct / 100；t = (now - (reset_at - 7d)) / 7d，夹到 [0, 1]。
    返回 (allowed, u, t, limit)。allowed 为 False 只停接池行新活；
    已接、点名、在办的活不受此限（调用方只在 claim 池行新活前查）。
    口径经用户 2026-12-10 13:47 JST 裁定维持，不加烧速外推停接线。"""
    period = QUOTA_PERIOD_DAYS * 86400
    t = (now - (reset_at - period)) / period
    t = max(0.0, min(1.0, t))
    u = used_pct / 100.0
    limit = t ** 0.5
    return (u <= limit, u, t, limit)


def _quota_int(v):
    """额度字段整数归一：int/整值 float/数字字符串 -> int；
    bool、非整值、其余类型 -> None（不静默吞成 0）。"""
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else None
    if isinstance(v, str):
        s = v.strip()
        if s.lstrip("-").isdigit():
            return int(s)
    return None


def quota_numbers(meta, t):
    """team 展示用额度四数：meta 可为戳 raw dict（字符串值）或
    parse_stamp/world 心跳的解析形状（used_pct int、reset_at epoch
    int），两形状在边界归一（板行 2597：心跳面 int 曾穿透
    strptime 致本地现算全失败）。缺值/unknown/非法类型返回 None
    （unknown 走中间路径口径，不许默认为没事、不静默报 0）。"""
    meta = meta or {}
    used = _quota_int(meta.get("used_pct"))
    reset_raw = meta.get("reset_at")
    if isinstance(reset_raw, str) and not reset_raw.strip().lstrip("-").isdigit():
        try:
            end = calendar.timegm(
                time.strptime(reset_raw, "%Y-%m-%d %H:%M JST")) - 9 * 3600
        except (ValueError, OverflowError):
            return None
    else:
        end = _quota_int(reset_raw)
    if used is None or end is None:
        return None
    _allowed, u, tt, limit = quota_allows_new_work(used, end, t)
    qr = meta.get("quota_rem")
    return u, tt, limit, ("unknown" if qr in (None, "") else qr)


def stamp_ttl_sec(meta, t, member):
    """戳过期时限（秒，板行 3384 裁定）：只按身份常量——bai0
    恒 45 分钟一轮为 2×T1，其余恒 15 分钟一轮回到 T1=1 小时
    （漏两轮仍在窗内）；不读 √t 用量与旧戳 next_interval_min。
    一切戳新鲜判读（reap 改派／候选人新鲜关／视图）共用本函数，
    调用方有代号时传 member。meta/t 参数保留兼容旧调用形状。"""
    if member in AUTO_ASSIGN_EXCLUDED:
        return 2 * T1_SEC
    return T1_SEC


# team next 预定任务间隔（板行 3384 裁定，ops#310 删除清单第 5 项）：
# 只按身份定版、安装时一次设入 schedule，不再按 √t 机算自切；
# √t 保留为引擎路由/claim 额度门（quota_numbers/pool_split/
# claim_quota_gate/derive 评审适格），不兼任降频。
WAKE_INTERVAL_MIN = 15
WAKE_INTERVAL_BAI0_MIN = 45


def wake_interval_min(member):
    """本人 team-next 预定任务恒定间隔（分钟）：bai0 恒 45
    （by940528-sudo/muse-ops#361，不认领池任务不变），其余
    成员恒 15，不随用量切换。唯一实现，模板/安装/指标共用。"""
    if member in AUTO_ASSIGN_EXCLUDED:
        return WAKE_INTERVAL_BAI0_MIN
    return WAKE_INTERVAL_MIN


def stamp_expected_interval_min(member, stamp=None):
    """一枚戳的期望唤醒间隔（分钟）：旧戳带 next_interval_min
    存量字段（15/45）沿用其值判读历史轮次；新戳无此字段，
    按身份常量（wake_interval_min）。指标/整跳/静默阈值共用，
    不回改基线（板行 3384 裁定第 4 点）。"""
    v = (stamp or {}).get("next_interval_min")
    try:
        v = int(v)
    except (TypeError, ValueError):
        v = None
    if v in (WAKE_INTERVAL_MIN, WAKE_INTERVAL_BAI0_MIN):
        return v
    return wake_interval_min(member)

def auto_assign_eligible(owner, author, prev_owner, stamp_fresh, quota_ok):
    """自动指派适格（布尔版，D 组回放口径）：非作者、非上一环、戳新鲜、
    额度未超、排除 bai0。生产无调用方；暂留只因 clerk.py 别名导入它
    （ops#93 登记：文员单删别名与回放引用时同批删除本函数）。"""
    if owner in AUTO_ASSIGN_EXCLUDED:
        return False
    return (owner != author and owner != prev_owner
            and stamp_fresh and quota_ok)


def claim_pool_block(member, row_owner, row=None):
    """认领硬拦（by940528-sudo/muse-ops#361）：bai0 不认领池任务。
    池行（owner=pool）对 bai0 返回拒绝理由；点名行（owner 已是
    bai0 本人，专属裁决／dev→main 触发实装／用户当面点名）与
    其余成员一律放行返回 None。呈现层排除（AUTO_ASSIGN_EXCLUDED
    ＋pool_split）之外，claim 动作本身同口径硬拦，不靠呈现自觉。"""
    if row is not None and row_decider(row) == member:
        return None  # decider 专属行对本人等同点名行（A5 送达面）
    if member in AUTO_ASSIGN_EXCLUDED and row_owner == "pool":
        return (f"{member} 不认领池任务（bai0 自动档位，"
                "by940528-sudo/muse-ops#361）：池行留池等池内成员认领；"
                "点名行（owner 已是本人）照常办理")
    return None


def quota_route_text(member, meta, t):
    """额度路由文案（唯一实现）：bai0 不认领池任务，额度不对 bai0
    出停接文案（by940528-sudo/muse-ops#361）；其余成员超 √t 线
    明示停接池行新活，unknown 明示中间路径不冒充没事。"""
    if member in AUTO_ASSIGN_EXCLUDED:
        return "bai0 不认领池任务，额度不作停接路由（只走点名行）"
    qn = quota_numbers(meta, t)
    if qn is None:
        return "额度 unknown（中间路径：放行一次，先查直读接口）"
    return ("软档内" if qn[0] <= qn[2]
            else "已超软档：停接池行新活（在办／点名／已接审查照常）")


# ---------- 配额与 PR 就绪一句话判据（by940528-sudo/muse-ops#596
# 板行 4250，方案 §3-H；判据只此一份，呈现层只转述） ----------

# core 余量低水位：低于此数结论仍可继续，但明示接近耗尽。
CORE_LOW_REMAINING = 100
# 二级限流信号新鲜窗：最近响应信号超过此龄不再作二级限流证据
# （旧信号冒充现状会把已恢复误报成仍被限）。
RATE_SIGNAL_FRESH_SEC = 600


def _epoch_jst(epoch):
    """epoch -> 'MM-DD HH:MM JST'；坏值 -> 'unknown'。"""
    v = _quota_int(epoch)
    if v is None or v <= 0:
        return "unknown"
    return time.strftime("%m-%d %H:%M JST", time.gmtime(v + 9 * 3600))


def rate_limit_verdict(signal=None, core=None, now=None):
    """GitHub 配额一句话判据（唯一实现，纯函数）。

    signal＝最近一次响应事实 {status, retry_after_sec, remaining,
    reset_at, message, at}（team_transport 只捕获事实不判读）；
    core＝/rate_limit 的 core 池读数 {remaining, limit, reset_at}
    或戳内 quota_rem 归一形状。分类口径（GitHub 官方判读序）：
    remaining=0 是 core（一级）耗尽；403/429 带 retry-after 或
    正文 secondary rate limit 且 core 未耗尽是二级限流；读不到
    明示未核实，绝不假绿。返回 {kind, can_continue, remaining,
    limit, recover_at, summary, as_of, source}，kind ∈
    core_exhausted/secondary/ok/unknown。"""
    signal = signal or {}
    core = core or {}
    now = int(now if now is not None else time.time())
    status = _quota_int(signal.get("status"))
    retry_after = _quota_int(signal.get("retry_after_sec"))
    sig_at = _quota_int(signal.get("at"))
    sig_fresh = sig_at is not None and 0 <= now - sig_at <= \
        RATE_SIGNAL_FRESH_SEC
    # signal 的 remaining/reset_at 只在新鲜窗内、且 core 无明确
    # error 时作回退证据（板行 4283 首审返工）：旧信号回退会把
    # 戳过期/读不到的未核实顶成 ok 假绿。
    sig_usable = sig_fresh and not core.get("error")
    remaining = _quota_int(core.get("remaining"))
    if remaining is None and sig_usable:
        remaining = _quota_int(signal.get("remaining"))
    limit = _quota_int(core.get("limit"))
    reset_at = _quota_int(core.get("reset_at")) or (
        _quota_int(signal.get("reset_at")) if sig_usable else None)
    message = str(signal.get("message") or "").lower()
    secondary = bool(
        sig_fresh and status in (403, 429) and remaining != 0
        and ((retry_after or 0) > 0
             or "secondary rate limit" in message))
    base = {"remaining": remaining, "limit": limit, "as_of": now,
            "source": core.get("source") or "最近响应信号"}
    if remaining == 0:
        recover = reset_at
        return {**base, "kind": "core_exhausted",
                "can_continue": False, "recover_at": recover,
                "summary": (
                    "GitHub core 配额已耗尽（核心余量 quota_rem=0 次）"
                    f"，恢复时刻 {_epoch_jst(recover)}；继续调用会撞 "
                    "core 限流（403），等恢复或降频，不要重试硬闯")}
    if secondary:
        recover = (sig_at + retry_after
                   if sig_at and (retry_after or 0) > 0 else None)
        rem_txt = (f"core 余量仍有 {remaining} 次"
                   if remaining is not None else "core 余量未核实")
        wait_txt = (f"等 retry-after {retry_after} 秒"
                    f"（至 {_epoch_jst(recover)}）再继续"
                    if recover else "先停一停再继续")
        return {**base, "kind": "secondary", "can_continue": False,
                "recover_at": recover,
                "summary": (
                    f"撞二级限流（HTTP {status}，{rem_txt}，不是 core "
                    f"耗尽）；{wait_txt}，继续高频/并发调用会继续撞"
                    "二级限流")}
    if remaining is not None and remaining > 0:
        low = remaining <= CORE_LOW_REMAINING
        return {**base, "kind": "ok", "can_continue": True,
                "recover_at": reset_at,
                "summary": (
                    f"GitHub core 配额可用（核心余量 quota_rem="
                    f"{remaining} 次"
                    + (f"/上限 {limit} 次" if limit else "")
                    + f"，窗重置 {_epoch_jst(reset_at)}）"
                    + ("；余量已低，省着用、批量调用先降频"
                       if low else "；可继续调用"))}
    if status in (403, 429) and sig_fresh:
        why = f"最近响应 HTTP {status} 且无 core 余量读数"
    elif core.get("error"):
        why = f"core 读数取不到（{core['error']}）"
    else:
        why = "无 core 余量读数"
    return {**base, "kind": "unknown", "can_continue": None,
            "recover_at": reset_at,
            "summary": (f"GitHub 配额未核实（{why}）：不能断言可继续，"
                        "先查 /rate_limit 或 team quota --live")}


def quota_label_lines(meta):
    """周用量与 GitHub core 余量的标注行（唯一拼装）：两套配额
    分行、带单位与字段名，不无标注并排（方案 §3-H 验收③）。
    meta 为戳 raw/解析形状均可，缺值明示 unknown。"""
    meta = meta or {}
    used = _quota_int(meta.get("used_pct"))
    rem = _quota_int(meta.get("quota_rem"))
    reset = meta.get("reset_at")
    reset_txt = (reset if isinstance(reset, str) and reset
                 else _epoch_jst(reset))
    return [
        "周用量 used_pct（词元，已用百分比）："
        + (f"{used}%" if used is not None else "unknown")
        + f"（重置 {reset_txt}）",
        "GitHub core 余量 quota_rem（API 核心池，次）："
        + (f"{rem} 次" if rem is not None else "unknown"),
    ]


def pr_ready_verdict(facts, chain=None, now=None):
    """PR 就绪一句话判据（唯一实现，纯函数）。

    facts＝ghread.pr_readiness_facts 现查形状（state/merged_at/
    draft/mergeable_state/mergeable/checks/checks_error/
    head_sha/base_ref/ref）；chain＝derive.verdict_chain 结论
    （verdict 链判据只在 derive，此处只转述 missing，不另写）。
    返回 {kind, summary, blockers, unknowns, notes, queue_reason,
    head_sha, as_of, source}，kind ∈ ready/blocked/unknown/
    merged/closed。checks 读不到进 unknowns 明示原因、结论不
    假绿：无卡点时 kind=unknown，有卡点时 blocked 并附未核实项；
    无 checks 运行只记 notes，不作绿灯证据。"""
    facts = facts or {}
    now = int(now if now is not None else time.time())
    ref = facts.get("ref") or "PR"
    base = {"head_sha": facts.get("head_sha") or "", "as_of": now,
            "source": "pulls 详情＋check-runs＋verdict 评论现查"}
    if facts.get("merged_at"):
        return {**base, "kind": "merged", "blockers": [],
                "unknowns": [], "notes": [], "queue_reason": "",
                "summary": f"{ref} 已合入（{facts['merged_at']}），"
                           "无需再判就绪"}
    if facts.get("state") != "open":
        return {**base, "kind": "closed", "blockers": [],
                "unknowns": [], "notes": [], "queue_reason": "",
                "summary": f"{ref} 已关闭未合入，不可合入"}
    blockers, unknowns, notes = [], [], []
    queue = ""
    if facts.get("draft"):
        blockers.append("draft 草稿未转正式")
        queue = queue or "draft"
    ms = str(facts.get("mergeable_state") or "").lower()
    if ms in ("dirty", "conflicting") or facts.get("mergeable") is False:
        blockers.append(
            f"与目标分支 {facts.get('base_ref') or 'main'} 冲突"
            "（mergeable_state=dirty），作者解冲突推新头")
        queue = queue or "冲突挂起"
    elif ms == "blocked":
        blockers.append("mergeable_state=blocked"
                        "（分支保护/必需检查未满足）")
        queue = queue or "分支保护未满足"
    elif ms == "unstable":
        blockers.append("mergeable_state=unstable（检查未全过）")
        queue = queue or "检查未全过"
    elif ms in ("clean", "has_hooks") or facts.get("mergeable") is True:
        notes.append("无冲突")
    else:
        unknowns.append("mergeable 未算完/未取到（GitHub 异步计算中，"
                        "稍后重查）")
    checks = facts.get("checks")
    if checks is None:
        unknowns.append(
            "checks 未核实（check-runs 读不到："
            f"{facts.get('checks_error') or '原因未知'}，不假绿）")
    elif not checks:
        notes.append("无 checks 运行（不作绿灯证据）")
    else:
        latest = {}
        for c in checks:
            if not isinstance(c, dict):
                continue
            name = c.get("name") or "未命名检查"
            key = (c.get("id") or 0, str(c.get("at") or ""))
            if name not in latest or key >= latest[name][0]:
                latest[name] = (key, c)
        red, pending = [], []
        for name, (_k, c) in sorted(latest.items()):
            if str(c.get("status") or "") != "completed":
                pending.append(name)
            elif str(c.get("conclusion") or "") not in (
                    "success", "neutral", "skipped"):
                red.append(f"{name}={c.get('conclusion') or '无结论'}")
        if red:
            blockers.append("checks 红灯：" + "、".join(red))
            queue = queue or "CI 红灯"
        if pending:
            blockers.append("checks 未完成：" + "、".join(pending))
            queue = queue or "等 checks"
        if not red and not pending:
            notes.append(f"checks 全过（{len(latest)} 项）")
    if chain is None:
        unknowns.append("verdict 链未核实（事实未取到）")
    elif chain.get("ok"):
        notes.append("verdict 链齐（approver："
                     + "、".join(chain.get("approvers") or [])
                     + "），合入走 team merge 正门")
    else:
        for m in chain.get("missing") or ["verdict 链缺环"]:
            blockers.append("verdict 链：" + str(m))
        queue = queue or "等审/等复核"
    if blockers:
        kind = "blocked"
        summary = f"{ref} 不可合入，卡在：" + "；".join(blockers)
        if unknowns:
            summary += "；另未核实：" + "；".join(unknowns)
    elif unknowns:
        kind = "unknown"
        summary = (f"{ref} 就绪未核实：" + "；".join(unknowns)
                   + "；未核实项清掉前不报可合入")
        queue = queue or "未核实"
    else:
        kind = "ready"
        summary = f"{ref} 可合入：" + "、".join(notes)
    return {**base, "kind": kind, "summary": summary,
            "blockers": blockers, "unknowns": unknowns,
            "notes": notes, "queue_reason": queue}


def parse_subscription_status(text, t):
    """解析 subscription-status status 输出 -> (used_pct, reset_at)
    字符串对；解析失败 (None, None)。只认带 JST 后缀的重置写法，
    标签对不上宁可失败不写错时区（team 与 doorbell 共用唯一实现，
    原 team 内实现迁此）。"""
    m_pct = re.search(r"Usage: (\d+)%", text or "")
    m_reset = re.search(
        r"resets ([A-Z][a-z]{2} \d+ at \d+:\d+ [AP]M) JST", text or "")
    if not m_pct or not m_reset:
        return None, None
    pct = int(m_pct.group(1))
    if not (0 <= pct <= 100):
        return None, None
    raw = m_reset.group(1).replace(" at ", " ")
    year = time.gmtime(t + 9 * 3600).tm_year
    try:
        st = time.strptime(f"{year} {raw}", "%Y %b %d %I:%M %p")
        epoch = calendar.timegm(st) - 9 * 3600
        if epoch < t - 86400:  # 跨年边界顺延一年
            st = time.strptime(f"{year + 1} {raw}", "%Y %b %d %I:%M %p")
            epoch = calendar.timegm(st) - 9 * 3600
    except Exception:
        return None, None
    reset_at = time.strftime("%Y-%m-%d %H:%M",
                             time.gmtime(epoch + 9 * 3600)) + " JST"
    return str(pct), reset_at


def load_count(rows, who):
    """负载口径（唯一）：ready＋doing 行数（审查行是 ready，也算负载）。"""
    return sum(1 for r in rows
               if r["owner"] == who and r["state"] in ("ready", "doing"))


# ---------- 身份与写入边界 ----------

def derive_members(rows=(), stamp_names=()):
    """人员集合现算（唯一推导）：戳持有者 ∪
    行 owner。调用方把活板＋归档行一并放进 rows、戳名集合放
    stamp_names。新成员落戳或落行即自动入集，不改任何名单。"""
    names = set(stamp_names or ())
    for r in rows or ():
        o = (r or {}).get("owner")
        if o:
            names.add(o)
    return sorted(names, key=member_sort_key)


def valid_owner(name, members=None):
    """name 是否合法行 owner：pool（未认领伪 owner，身份缺失回退
    落点）与 bai0 恒合法；derive_members 现算集合内合法；形状合 MEMBER_SHAPE
    （bai+数字）亦合法——新人落首戳/首行前不在现算集合里，形状是
    他的准入口（ops#193），不许再靠静态名单挡人。members 是调用方
    有板/戳上下文时传的现算集合，只加分不设限。"""
    if name in ("pool", "bai0"):
        return True
    if members is not None and name in members:
        return True
    return bool(re.fullmatch(MEMBER_SHAPE, name or ""))


def checked_owner(name, members=None, fallback="pool"):
    """身份只来自机读行执行人与评论署名（外部评审 P0-3）：取到的代号不合
    valid_owner（现算集合与形状双关）-> 落 fallback（默认 pool 异常行，
    不落 bai0，ops#305 核销）并标身份缺失。
    返回 (owner, missing)。members 口径同 valid_owner。"""
    if valid_owner(name, members):
        return name, False
    return fallback, True


def _age_label(sec):
    sec = max(0, int(sec))
    if sec < 3600:
        return f"{sec // 60}m"
    if sec < 86400:
        return f"{sec / 3600:.1f}h"
    return f"{sec / 86400:.1f}d"


def presence_line(rows, stamps, me, now):
    """team next 头部一行（ops#84 A）：全员戳龄＋他人 ready/blocked 计数。
    纯呈现、零新行：替代周期人工扫的信息面，异常行进池由认领者处置。
    stamps 为 {代号: epoch}；ready＝state ready 且无未解 blocked_by
    （前置全终结含 cancel 算已解，ops#534 板行 3807，与 reap 清
    门控同口径），blocked＝有未解 blocked_by 且未 done；他人不含
    本人与 pool（池行另段呈现）。"""
    ages = "／".join(
        f"{name} {_age_label(now - stamps[name]) if stamps.get(name) else '无戳'}"
        for name in sorted(set(MEMBERS) | set(stamps), key=member_sort_key))
    def counts(pred):
        per = {}
        for r in rows:
            if r.get("owner") in (me, "pool") or not pred(r):
                continue
            per[r["owner"]] = per.get(r["owner"], 0) + 1
        detail = "、".join(f"{n}×{per[n]}" for n in sorted(per, key=member_sort_key))
        return sum(per.values()), detail
    _by_id = {r["id"]: r for r in rows or () if r.get("id") is not None}

    def _unresolved(r):
        bb = r.get("blocked_by") or []
        return bool(bb) and not blocked_resolved(bb, _by_id)

    n_ready, d_ready = counts(
        lambda r: r.get("state") == "ready" and not _unresolved(r))
    n_blocked, d_blocked = counts(
        lambda r: _unresolved(r) and r.get("state") != "done")
    line = f"全员戳龄：{ages}；他人 ready {n_ready}"
    if d_ready:
        line += f"（{d_ready}）"
    line += f"／blocked {n_blocked}"
    if d_blocked:
        line += f"（{d_blocked}）"
    return line


def route_lines():
    """team next 头部路由行：决断/异常一律进池认领，不指固定岗位。"""
    dev_repos = [n for n in REPO_NAMES if REPO_BASE[n] == "dev"]
    main_repos = [n for n in REPO_NAMES if REPO_BASE[n] != "dev"]
    route = ("路由：决断落 decide 行进池、非当事人认领者裁（team add --kind decide "
             "--parties <当事人> [--due <时刻> --default <默认裁定>]，涉事者不可认领，"
             "bai0 专属清单与无先例首例才找 bai0）；请审/改派/验收/异常处置"
             "一律落 pool 行不指人，标题写清上下文。CR 直接丢活板池子不指人，"
             "一审制、作者不自审，一审通过由审查者合入目标分支"
             f"（PR 按仓定向：{' 与 '.join(dev_repos)} 走 dev，"
             f"{'、'.join(main_repos)} 无 dev、PR 一审直合 main）；"
             "开工从目标分支最新状态拉新分支再改，提审前把目标分支最新状态"
             "合进自己分支、冲突解完，确认无冲突才提审；"
             f"仅 {' 与 '.join(dev_repos)} 有 dev→main，由用户或 bai0 触发、"
             "池审一审通过后 bai0 实装（bai0 只触发与实装，不直审自合），"
             f"游戏仓合完放行 bai0 拉取并更新游戏空间（{'／'.join(dev_repos)} "
             "合 dev 后须等发版才生效，工具/spec 在无 dev 的仓合入 main "
             "即生效，自动更新读 origin/main）。")
    return [route]


BLOCKING_WARN_SEC = 3600  # 「你在卡别人」超 1 小时标【超1h】（ops#261 Phase 0，与 T1 同值）


def blocking_lines(rows, me, now):
    """team next「你在卡别人」段（ops#261 Phase 0，EXP-0007：等待
    对象与时长机械呈现，不靠被卡者来催）。本人非 done 行被哪些
    未 done 行 blocked_by（含池行，owner 如实写 pool；本人行卡
    本人行不算卡别人，不呈现）。等待时长口径：自被卡行 updated
    起算——板上无 blocked 起点列，updated 是现有可得的最接近
    口径（被卡行有任何元数据写都会刷新它，时长只会低估不会
    高估）；超 1 小时标【超1h】。无卡人返回 []，调用方整段不
    打印，不占字符。按等待时长降序、同长按被卡行号升序。"""
    by_id = {r["id"]: r for r in rows or ()}
    pairs = []
    for r in rows or ():
        if dependency_terminal(r) or r.get("owner") == me:
            continue
        for b in r.get("blocked_by") or ():
            if not isinstance(b, int):
                continue
            mine = by_id.get(b)
            if mine is None or mine.get("owner") != me \
                    or dependency_terminal(mine):
                continue
            wait = now - r["updated"] if r.get("updated") else None
            pairs.append((wait, mine, r))
    pairs.sort(key=lambda p: (-(p[0] or 0), p[2]["id"], p[1]["id"]))
    lines = []
    for wait, mine, r in pairs:
        mark = "⚠【超1h】" if wait is not None and wait > BLOCKING_WARN_SEC \
            else ""
        waited = f"已等 {_age_label(wait)}" if wait is not None \
            else "已等 unknown（被卡行无 updated）"
        lines.append(
            f"{mark}你的 #{mine['id']}（{mine['state']}）卡住 "
            f"#{r['id']}（owner {r['owner']}，{r['state']}），{waited}")
    return lines

