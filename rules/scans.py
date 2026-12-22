#!/usr/bin/env python3
"""rules.scans — 扫描类判据（ops#653：覆盖/origin/升级/@/关单事实）。

与 rules.predicates 同属判据层：纯判读、不产动作。拆分只为体量门
（单文件 ≤1000 行），判据单点不变、定义只住一处。
"""

import os
import re
import sys
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "clerk"))
import teamlib  # noqa: E402
import gh  # noqa: E402
from rules.policy import ORIGIN_CHECK_GRACE_SEC # noqa: E402 阈值单点
from schema import (  # noqa: E402
    _INLINE_CODE_RE, author_identity, clean_body, find_command,
    parse_machine_line, parse_signer,
)
from .predicates import PREFIX, XREPO_REPOS, parse_command_signer  # noqa: E402


# 裁定口径（ops#84 评论 7617068550；2h 宽限已删并加自销，
# by940528-sudo/muse-ops#526 板行 3780 裁定评论 7770904485）：
# 仅 muse-ops、仅 T0 后新建的 open Issue、无对应 ref 板行
# （任一状态含归档算覆盖）、标题为总单/档案单形态豁免
# （teamlib.is_standing_title，子串提及不豁免，ops#549）->
# 检出即建 kind=check 池行（不设宽限窗），幂等；真行出现/
# 单关闭/标题改豁免后未认领 check 行由扫描自动销（照搬 origin
# 检查自销模式，reconciler.reconcile_ops_issue_coverage）。
# T0 以常量记上线时刻：取本件实施时刻（2026-12-11 19:16 JST），
# 不回扫存量。改 T0 只改此常量。
OPS_ISSUE_COVERAGE_T0 = 1796984179  # 2026-12-11 19:16 JST




# ---------- 二档-B5：拆分/派生/续办单缺 origin 文员落 check 行 ----------
# 口径：by940528-sudo/muse-ops#505 评论 7733274713 bai0 裁定二档-B5
# 改后采纳（范围补续办对齐三处；强度选文员落 check 行、不硬拦）；
# 规范文本随 by940528-sudo/muse-ops#508 落地，机械承载本件（板行
# 3500）。判据与合同 lint 正本 tools/wo-contract-lint.py 同组词/
# 同 origin 形态（跨仓镜像，改一处须同步另一处）：标题含拆分/派生
# 类词即派生单，机读头 origin 须为 by940528-sudo/<仓>#N[ §…] 或
# 本仓 GitHub issue/pull/blob URL；无机读头、origin 缺失/为空/形态
# 不合规一律算缺。T0 后新建单才检（不回扫存量，防上线洪峰），建单
# 30 分钟宽限给开单人自改/lint 提示窗口；补齐或关单后未认领
# check 行由扫描自动销（reconciler.reconcile_origin_check_scan）。
ORIGIN_CHECK_T0 = 1797336600  # 2026-12-15 21:10 JST（本件实施时刻）




ORIGIN_DERIVED_RE = re.compile(
    r"Phase|拆分|派生|子单|子任务|续办|返工|复审|按设计|设计实施|承接|落实.*裁定")


_ORIGIN_VALUE_RE = re.compile(
    r"^(?:by940528-sudo/[A-Za-z0-9_.-]+#\d+(?:\s+§\S.*)?|"
    r"https://github\.com/by940528-sudo/[A-Za-z0-9_.-]+/"
    r"(?:issues|pull)/\d+(?:#\S*)?|"
    r"https://github\.com/by940528-sudo/[A-Za-z0-9_.-]+/blob/\S+)$")


_WO_HEAD_RE = re.compile(r"^```yaml[ \t]+wo[ \t]*\n(.*?)^```[ \t]*$",
                         re.M | re.S)


def origin_missing(title, body):
    """派生类单缺合规 origin -> 命中的标题词；否则 None。

    非派生类标题恒 None（不误报）；派生类标题下机读头 origin
    合规才放行，其余（无头/缺字段/空值/形态不合规）返回命中词
    供落行标题写明判据。"""
    m = ORIGIN_DERIVED_RE.search(title or "")
    if not m:
        return None
    head = _WO_HEAD_RE.search(body or "")
    if head:
        # 解析镜像 lint parse_head：键不认缩进、重复字段取末值，
        # 否则 lint 仍红而 check 行已被销/未落，判据两面不一致。
        val = None
        for line in head.group(1).splitlines():
            kv = re.match(r"^origin:\s*(.*)$", line.rstrip())
            if kv:
                val = re.split(r"\s+#", kv.group(1), maxsplit=1)[0].strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                    val = val[1:-1]
        if val is not None and _ORIGIN_VALUE_RE.match(val):
            return None
    return m.group(0)


def _iso_epoch(s):
    try:
        return int(datetime.fromisoformat(
            str(s).replace("Z", "+00:00")).timestamp())
    except (TypeError, ValueError):
        return 0


# ---------- 评论请裁／需落行捕手 ----------
# 两路：本仓评论事件即时判、muse-ops 开放单评论随定时扫描判。
# 判据：正文（剥引用/代码块）含请裁/需落行形态，且无覆盖证据。
# 覆盖只认两样：任一板行标题/src 引该评论 id，或评论明写已落行
# 声明（已落行…板行 N／已落板行 N／新落板行 N／已派：板行 N／
# 对应行号为板行 N 等动词形态）且 N 在板/归档；评论头引自己的
# 工作行号不算覆盖。收口/已派回帖复述规则原文里的「请裁」枚举
# 名词形态（请裁或／请裁、／请裁事项／请裁默认）不是新请求，
# 判读前剥除，避免递归补落（by940528-sudo/muse-ops#382 板行 2123-2127、2200）。
# 命中建 kind=check 行给评论署名者（无署名落 pool），行文写明正确
# 动作：同动作落 decide 行进池请认领者裁，bai0 专属才找 bai0。
# src 带评论 id 幂等（板＋归档双查，两路同口径）。扫描只判 T0 后评论。
# 信任边界：本仓 muse-pings 为 public，事件路与斜杠命令同过
# event_authorized 授权门，未过不建行（署名只是正文文本，可冒充）；
# muse-ops 为 private，能评论者限仓内协作者，扫描路快照带
# author_association 时同样过门，缺失（旧夹具）按 private 仓口径放行。
# 正则中「值日」仅为存量评论措辞的输入识别（请值日裁/值日裁定），
# 命中后的处置一律落池行，不再路由固定岗位。
COMMENT_ESCALATION_T0 = 1797057900  # 2026-12-12 15:45 JST


_ESCALATION_RE = re.compile(
    r"需落行|需要落行|待落行|请[^。\n]{0,16}落行|请裁|待裁\s*[:：]"
    r"|请\s*(?:bai0|值日|bai\d+)[^。\n]{0,8}裁")


_ESCALATION_DONE_RE = re.compile(r"已裁|裁定如下|值日裁定|按裁决授权")


# 否定形态：无需/不需/不用/不必＋落行/请裁是明确的非请求，判读前剥掉；
# 剥除不跨句读标点，避免吞掉同句后半的真请裁。无/没有/不存在/
# 未见＋请裁/待裁（名词性「无停件请裁项」「无待裁事项」，
# by940528-sudo/muse-ops#509 误报链首帖评论 7731335266）同为
# 明确非请求一并剥除；该支只认请裁/待裁不认需落行——「无对应行
# 需落行」是真请求，不得吞。无/没有/不存在/未见支只认名词性
# 否定结论（请裁项/请裁事项/待裁事项一类）：「无对应板行请裁定
# 走哪条」是动词性真请求，无逗号形态同样不许吞（pings#174
# 一审打回第 2 条）。「请裁条件未触发」是核销结论句，不是新
# 请求，同样剥除。
_ESCALATION_NEG_RE = re.compile(
    r"(?:无需|无须|不需|不用|不必|不需要)[^。；;，、\n]{0,8}?"
    r"(?:落行|请裁|请[^。；;，、\n]{0,8}?裁|裁)"
    r"|(?:无|没有|不存在|未见)[^。；;，、\n]{0,10}?"
    r"(?:请裁|待裁)(?:项|事项|事宜)"
    r"|请裁条件未触发|未触发请裁条件")

# 引用语境：行内引号（「」『』“”）内是引用原文（单据验收/停止
# 规则条件句、原帖措辞），不是作者本人的新请求，判读前剥除
# （by940528-sudo/muse-ops#509：核销帖引用「…落decide行进池
# 请裁」条件句再次触发捕手形成自触发链，板行 3477）。作者本人
# 的请求写在引号外照常触发；整帖只有引号内字面不建行。
_ESCALATION_QUOTED_RE = re.compile(
    r"「[^」\n]*」|『[^』\n]*』|“[^”\n]*”")


# 裁决段内另起新请裁的强形态：需落行/请…落行/请<人>裁。
# 裸「请裁」在裁决段内多为回指已裁事项（如「请裁事项维持原判」），不算新请裁。
_ESCALATION_STRONG_RE = re.compile(
    r"需落行|需要落行|待落行|请[^。\n]{0,16}落行"
    r"|请\s*(?:bai0|值日|bai\d+)[^。\n]{0,8}裁")


# 描述性「请裁」：枚举/回指形态（有卡点、请裁或需…／卡点、请裁、
# 需…／评论 N 请裁事项）／请裁默认走…／请裁/需落行）是复述规则
# 或回指已派事项，不是向谁提出的请求，判读前剥除；真请求形态
# （请裁：／请裁定／请<人>裁／需落行／请裁事项已落行…）不受
# 影响，同行另有真请裁仍触发。
_ESCALATION_DESCRIPTIVE_RE = re.compile(
    r"请裁(?=或|、|/|默认)|(?<=\d\s)请裁(?=事项[）)])")


# 已落行声明的动词形态（收口/已派回帖的实际措辞）：只认带完成/
# 指派动词的板行号，裸引自己的工作行号（评论头「板行 N」）不算。
# 否定/未完成形态不算覆盖（审查打回，PR #111 评论 7672118241；
# 复审残留与轮次耗尽裁决冻结范围，评论 7672840396／7672941953）：
# 「未落板行 N」「请落板行 N」无完成前缀、「板行 N 覆盖不了」为
# 否定后接，均须仍触发补落行，不得吞真请裁。故落板行支要求
# 已/新/补完成前缀（容「已同动作落板行」间隔，间隔内不许夹
# 未/没/待/请/需），覆盖支排除覆盖不/没/无的否定后接；全部
# 完成形态支（已落行／已落板行／已派／对应行号／板行已覆盖）
# 统一加否定前导排除：单字非/未/没/无/不与复合并非/没有/
# 不是/尚未/未曾/不曾紧邻完成形态时不算覆盖（如「并非已落
# 板行 N」「没有对应行号为板行 N」「不是已派：板行 N」），
# 「已覆盖」与裸「覆盖」同加否定后接排除。
_NEG_PREFIX = (r"(?<!非)(?<!未)(?<!没)(?<!无)(?<!不)"
               r"(?<!并非)(?<!没有)(?<!不是)(?<!尚未)"
               r"(?<!未曾)(?<!不曾)")


_LANDED_ROW_RE = re.compile(
    _NEG_PREFIX
    + r"(?:已落行|(?<![未没待请需])落行[：:]|后续行|处置行)"
    r"[^。\n]{0,12}?板行\s*\**(\d+)"
    r"|" + _NEG_PREFIX
    + r"(?:已|新|补)[^。\n未没待请需]{0,6}?落(?:了)?板行\s*\**(\d+)"
    r"|" + _NEG_PREFIX + r"已派[：:]\s*板行\s*\**(\d+)"
    r"|" + _NEG_PREFIX + r"对应(?:板)?行(?:号)?(?:为|是|[：:])"
    r"\s*(?:板行\s*)?\**(\d+)"
    r"|" + _NEG_PREFIX + r"板行\s*\**(\d+)\**\s*"
    r"(?:待[^。\n]{0,12}?处置|已覆盖(?![不没无])|覆盖(?![不没无]))")


def _escalation_clean(body):
    """捕手判读前清洗（唯一口径）：引用块/代码块（clean_body）、
    行内引号引用原文、否定形态、描述性枚举形态逐层剥除，剩下的
    才是作者本人的请求面。_escalation_hit 与核销帖结构判定共用，
    两面不许各剥一套。"""
    text = _ESCALATION_QUOTED_RE.sub("", clean_body(body))
    return _ESCALATION_DESCRIPTIVE_RE.sub(
        "", _ESCALATION_NEG_RE.sub("", text))


def _escalation_hit(body):
    """评论正文是否含未办结的请裁/需落行形态；引用块、代码块不触发。

    裁决按整帖判：裁决标记行及其后续行属裁决段，不触发——裁决帖
    常为标题行＋逐项行，逐行判会把逐项行误判为新请裁。取舍：裁决段
    内只有强形态（需落行/请…落行/请<人>裁）才算同帖另起的新请裁，
    裸「请裁」回指不触发；裁决标记之前的行照常判。否定形态
    （无需/不需/不用/不必＋落行/请裁、无…请裁项、请裁条件未
    触发）、描述性枚举形态（请裁或/请裁、/请裁事项/请裁默认）
    与行内引号引用原文判读前剥除，不触发
    （by940528-sudo/muse-ops#509 防自触发）。"""
    text = _escalation_clean(body)
    in_ruling = False
    for line in text.splitlines():
        if _ESCALATION_DONE_RE.search(line):
            in_ruling = True
            continue
        pattern = _ESCALATION_STRONG_RE if in_ruling else _ESCALATION_RE
        if pattern.search(line):
            return line.strip()[:80]
    return None


# 捕手行核销/收口帖结论标记：结论为条件未触发/误报/已收口。
_ESCALATION_CLOSURE_RE = re.compile(
    r"收口|核销|误报|条件未触发|已\s*done|done\s*收口")
# 核销帖同帖另起新事项的裸请裁（另/新事项语境＋请裁定/请裁决，
# 或请裁定＋另一/新…）：是新请求不是回指，不算核销帖
# （pings#174 一审打回第 3 条，静默吞掉即误杀正例）。
_ESCALATION_NEW_MATTER_RE = re.compile(
    r"(?:另|新事项|新事)[^。\n]{0,20}?请裁"
    r"|请裁(?:定|决)[^。\n]{0,12}?(?:另|新)")
_CITED_ROW_RE = re.compile(r"板行\s*\**(\d+)")


def _escalation_self_closure(body, signer, rows):
    """结构性防自触发（by940528-sudo/muse-ops#509）：同一人就
    自己名下某捕手行（src=comment-escalation:…）发的核销/收口帖，
    结论为条件未触发/误报/已收口时，帖中残留的请裁/落行字面是
    对原事项的回指，不再生成新行——误报链在生成端断掉，不靠被
    叫起来的人反复核销。判据认板面结构（被引行是捕手行、owner
    与署名者同人）不靠关键词堆叠；同帖另起强形态新请裁
    （需落行/请…落行/请<人>裁，清洗后仍在）不算核销帖，照常
    建行，正例不误杀；同帖另起新事项的裸请裁（另/新事项语境）
    同样不算核销帖。"""
    if not signer:
        return False
    text = clean_body(body)
    if not _ESCALATION_CLOSURE_RE.search(text):
        return False
    cleaned = _escalation_clean(body)
    if _ESCALATION_STRONG_RE.search(cleaned):
        return False
    if _ESCALATION_NEW_MATTER_RE.search(cleaned):
        return False
    by_id = {r.get("id"): r for r in rows}
    for m in _CITED_ROW_RE.finditer(text):
        row = by_id.get(int(m.group(1)))
        if row is None:
            continue
        if (row.get("src") or "").startswith("comment-escalation:") \
                and row.get("owner") == signer:
            return True
    return False


def _escalation_covered(body, comment_id, rows, archived_ids,
                        archived_srcs=(), signer=None):
    if comment_id:
        cid = str(comment_id)
        for r in rows:
            if cid in (r.get("title") or "") or cid in (r.get("src") or ""):
                return True
        if any(cid in (src or "") for src in archived_srcs or ()):
            return True
    known = {r.get("id") for r in rows} | set(archived_ids or [])
    for m in _LANDED_ROW_RE.finditer(clean_body(body)):
        rid = next(g for g in m.groups() if g is not None)
        if int(rid) in known:
            return True
    return _escalation_self_closure(body, signer, rows)


# ---------- 用户评论 @ 点名自动落行（设计 §2.4 第 5 点，ops#462） ----------
# 用户（共用账号、无署名）在评论写 @baiN -> 该成员点名 work 行；
# @pool -> 广播行（ops#892 用户明示：指除 bai0 外全体成员，不
# 是 bai0 本身、也不是池内任一人认领即完）：owner pool＋meta
# broadcast=1，名册 derive_members 现算减 bai0/pool 冻结进 meta
# roster，各成员 team share 自记份额、齐后 claim
# --close-broadcast 关行，/done human:<评论id>:pool 不得单人销
# 未齐份额的广播行（rules.command _guard_done 同口径）。判据：
# 正文无整行 Agent: baiN 署名且无 [baiN]
# 评论头署名（后者为实施补充、已在 ops#462 声明：现行成员帖多只
# 带 [代号] 头，只认 Agent 行会批量误派生）；机器帖（文员标记、
# 合同 lint 标记、github-actions[bot]）不派生。目标认成员集合
# （derive_members 现算）内代号（含 bai0，与其他成员同规则，
# ops#469）与 pool；集合外不存在代号（如 @bai99）不派生；
# 引用块/围栏/行内代码内 @ 不派生（clean_body＋行内代码剥除）。
# 多目标逐人一行、同目标重复只一行；义务 id＝评论 id＋目标，
# src=user-mention:<ref>:<评论id>:<目标> 幂等（板＋归档双查，
# done/归档后重扫不复活；编辑新增目标补派生、删 @ 不撤回）。
# 落点同评论请裁捕手一趟扫描、零新增读取：schedule 复用 xrepo
# 已取评论面（全仓开放 PR 评论＋muse-ops/muse-pings 开放单评论，
# 其余仓开放 Issue 评论不在快照面、不扩面），本仓评论事件即时
# 一路。只判 T0 后创建或编辑的评论，存量无署名评论不回填。
# 呈现最高优先级：meta user_mention=1，team next 续航包/池呈现
# 置顶（teamlib.is_user_mention_row 唯一判据）。完成判据：@baiN
# 回帖证据（带署名）后 /done human:<评论id>:<目标> 销行，或
# team done 本行；@pool 广播行按份额判据（team share 登记、
# 齐后 --close-broadcast 关行）；认出成员误发（无署名判据误判）
# 补署名更正帖后消解。
USER_MENTION_T0 = 1797239280  # 2026-12-14 18:08 JST（板行 2899 认领时刻）


# 尾界不用 \b：Python 把中文算词字符，@bai5未决点… 代号紧贴
# 中文时 5 与未之间无词界会漏认（by940528-sudo/muse-ops#565
# 实证评论 7826994185）。只挡 ASCII 续写（@bai55/@bai5a/@pools
# 不误认），中文/标点紧贴照认。
_USER_MENTION_RE = re.compile(
    r"(?<![\w@/.~-])@(bai\d+|pool)(?![0-9A-Za-z_])")


_AGENT_SIGNER_RE = re.compile(
    r"^Agent:\s*" + teamlib.MEMBER_SHAPE + r"\s*$", re.M)


_MACHINE_POST_MARKS = ("<!-- clerk:", "<!-- wo-contract-lint -->")


def user_mention_targets(body, members):
    """无署名评论的 @ 目标列表（保序去重）；成员署名/机器帖返回 []。

    members 为 derive_members 现算集合；bai0 与其他成员同规则
    派生（ops#469），集合外不存在代号不派生。"""
    text = body or ""
    if text.lstrip().startswith(PREFIX):
        return []
    if any(mark in text for mark in _MACHINE_POST_MARKS):
        return []
    cleaned = clean_body(text)
    if _AGENT_SIGNER_RE.search(cleaned) or parse_signer(cleaned):
        return []
    cleaned = _INLINE_CODE_RE.sub(" ", cleaned)
    # bai0 恒入派生目标（与 teamlib.valid_owner 对 bai0 恒合法同
    # 口径）：现算集合通常已含 bai0（戳/行），显式并入防其一时
    # 不在集合时用户 @bai0 静默失效（ops#469）。
    allowed = set(members or ()) | {"bai0", "pool"}
    out = []
    for m in _USER_MENTION_RE.finditer(cleaned):
        target = m.group(1)
        if target in allowed and target not in out:
            out.append(target)
    return out


_B_PROPOSAL_MARKER_RE = re.compile(
    r"<!-- clerk:b-proposal:([\w-]+):([0-9a-f]+) -->")


def _close_facts(snap):
    """xrepo 快照 -> derive 事实面。PR：open＋窗口内 merged/closed
    （merged_at/base_ref 供 pr_merged 按 base_ref 判落地）；Issue：
    全仓 open＋窗口内 closed＋merged PR 关联单状态。快照面外实体
    谓词求值 unknown——事实取不到不误关（§2.2）。"""
    prs, issues = [], []
    for repo in XREPO_REPOS:
        data = snap.get(repo) or {}
        if data.get("error"):
            continue
        full = f"{gh.OWNER}/{repo}"
        seen_pr = set()
        for state, key in (("open", "open_prs"), ("closed", "merged_prs"),
                           ("closed", "closed_prs")):
            for pr in data.get(key) or []:
                if pr.get("number") in seen_pr:
                    continue
                seen_pr.add(pr.get("number"))
                prs.append({"repo": full, "number": pr.get("number"),
                            "state": state, "title": pr.get("title") or "",
                            "body": pr.get("body") or "",
                            # 作者代号：机读行执行人优先，次标题
                            # 署名/Agent 行（author_identity 单点）；
                            # 认不出为空，调用方不猜、不落行。
                            "author": (parse_machine_line(
                                           pr.get("body") or "")
                                       .get("author")
                                       or author_identity(
                                           pr.get("title") or "",
                                           pr.get("body") or "")),
                            "created_at": pr.get("created_at"),
                            "merged_at": pr.get("merged_at"),
                            "base_ref": pr.get("base_ref")})
        seen_issue = set()
        for state, key in (("open", "open_issues"),
                           ("closed", "closed_issues")):
            for it in data.get(key) or []:
                if it.get("number") in seen_issue:
                    continue
                seen_issue.add(it.get("number"))
                issues.append({"repo": full, "number": it.get("number"),
                               "state": state,
                               "title": it.get("title") or "",
                               "body": it.get("body") or "",
                               "created_at": it.get("created_at")})
        for num, state in (data.get("issue_states") or {}).items():
            if state and int(num) not in seen_issue:
                issues.append({"repo": full, "number": int(num),
                               "state": state, "title": "", "body": ""})
    return {"prs": prs, "issues": issues, "branches": []}


def _proposal_records(comments_map):
    """已发 B 级提议的反馈记录（反馈回路，§5）：提议标记评论之后
    首个行首 /close＝采纳、/hold＝驳回，无回音＝pending。只认非
    文员评论（标记评论本身含命令说明，不自证）。记录带提议
    key 与决断评论 id/url：驳回决断身份供去重键重武装，
    统计口径不变（每提议一条 record）。"""
    records = []
    for _num, comments in (comments_map or {}).items():
        if not comments:
            continue
        for idx, c in enumerate(comments):
            m = _B_PROPOSAL_MARKER_RE.search(c.get("body") or "")
            if not m:
                continue
            outcome, signer, verdict_url = "pending", None, ""
            verdict_id = None
            for later in comments[idx + 1:]:
                body = later.get("body") or ""
                if body.startswith("[文员]") or "<!-- clerk:" in body:
                    continue
                if find_command(body, "/close") is not None:
                    outcome = "accept"
                    signer = parse_command_signer(body)
                    verdict_url = later.get("html_url") or ""
                    verdict_id = later.get("id")
                    break
                if find_command(body, "/hold") is not None:
                    outcome = "reject"
                    signer = parse_command_signer(body)
                    verdict_url = later.get("html_url") or ""
                    verdict_id = later.get("id")
                    break
            records.append({"rule": m.group(1), "outcome": outcome,
                            "number": int(_num) if str(_num).isdigit()
                            else None, "signer": signer,
                            "proposal_key": (f"b-proposal:{m.group(1)}"
                                             f":{m.group(2)}"),
                            "proposal_id": c.get("id"),
                            "proposal_url": c.get("html_url") or "",
                            "verdict_id": verdict_id,
                            "verdict_url": verdict_url})
    return records


def parse_handoff(body):
    """`/handoff @对象 一句交接` 交接给人（收敛稿 §4，现行格式）；
    `/handoff [说明]` 无 @对象＝回池（by940528-sudo/muse-ops#302，
    设计 §9 Phase 3）。返回 {"target", "note"}：target 为 None 表示
    回池；@ 形态 note 为 None 表示缺交接说明。"""
    rest = find_command(body, "/handoff")
    if rest is None:
        return None
    rest = rest.strip().lstrip("｜| ").strip()
    m0 = re.match(r"@(\S+)(?:\s+(.*))?$", rest, re.S)
    if m0:
        note = " ".join(m0.group(2).split()) if m0.group(2) else None
        return {"target": m0.group(1), "note": note or None}
    return {"target": None,
            "note": " ".join(rest.split()) or None}


def _pr_closed_now(ev):
    """pr-opened 处理前校验 PR 当前状态（板行 1713，pings#80 时序：
    合入销行后迟到的 pr-opened 事件复活审查行）。返回 (已关闭, 措辞)
    或 None（判不准/仍 open）。证据序：对账快照（处理时刻现列，
    open 名单优先——关闭又重开以 open 为准）> 事件状态字段
    （enrich 现查优先于载荷快照，见 normalize_event）。快照里
    open/closed 均不见（窗口外/截断）时退事件字段，不误判。"""
    n = ev.get("number")
    data = (ev.get("xrepo") or {}).get(ev.get("repo")) or {}
    if data and not data.get("error"):
        if n in {p.get("number") for p in data.get("open_prs") or []}:
            return None
        for p in data.get("closed_prs") or []:
            if p.get("number") == n:
                return True, ("已合入" if p.get("merged_at")
                              else "已关闭（未合入）")
    if ev.get("pr_merged"):
        return True, "已合入"
    if ev.get("pr_state") == "closed":
        return True, "已关闭"
    return None


# ---------- 动作层内嵌判读归位（ops#612 R4） ----------
# reconciler 各类只组装动作；下列文本/src 形态判读的唯一实现在此，
# reconciler/reconciler.entry 不再内嵌正则另写口径。

def parse_done_human(rest, signer):
    """`/done human:[who:]<事项>` 判读 -> (who, item) 或 None。

    格式不合返回 None、事项为空返回 (who, "")（调用方分别出
    noop 说明）；who 缺省
    即署名者，user/baiN 前缀明示当事人。署名与当事人是否相符
    的授权判读在 done_human_authorized。"""
    m = re.match(r"^human\s*[:：]\s*(.+)$", (rest or "").strip(), re.S)
    if not m:
        return None
    item = " ".join(re.split(r"[｜|]", m.group(1))[0].split())
    who = signer
    wm = re.match(r"^(user|bai\d+)\s*[:：]\s*(.+)$", item)
    if wm:
        who, item = wm.group(1), wm.group(2).strip()
    return who, item


def done_human_authorized(who, signer):
    """human 落痕授权：当事人本人署名，或 user 事项由 bai0 转达。"""
    return who == signer or (who == "user" and signer == "bai0")


def user_mention_item(item):
    """human 事项是否为用户点名义务 id（<评论id>:<目标>）形态。"""
    return bool(re.fullmatch(r"\d+:(?:bai\d+|pool)", item or ""))


def parse_acceptor_name(body, default):
    """单据正文「验收人：<名>」声明 -> 呈现名；无声明用 default；
    旧口径「验收人：值日/pool」归池内认领者呈现。"""
    m = re.search(r"验收人\s*[:：]\s*([^\s｜|。；]+)", body or "")
    name = m.group(1) if m else default
    return "池内认领者" if name in ("值日", "pool") else name


def src_issue_number(src, prefix):
    """机制 src 形态 -> 单号：<prefix><单号> 全匹配才认，否则 None。
    norow/origin-check/b-proposal 三机制自销判读共用，不各写正则。"""
    m = re.fullmatch(re.escape(prefix) + r"(\d+)", src or "")
    return int(m.group(1)) if m else None
