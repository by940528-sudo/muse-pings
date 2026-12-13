#!/usr/bin/env python3
"""bookkeep — 文员机械记账纯函数（ops#83 [T2]：M10 轮次机械计数＋
M11 状态块免手工）。

M10 轮次计数：计数器单位＝PR 链（spec 参考层《仓库工作流》CR 节
「轮次预算」），上限 3；计轮事件穷举三类——审查打回（文员 /verdict
changes 机械可观测，自动计数）、异议往返、改派重开（后两类非机械
可观测，由经手人以 /round 声明事件、计数与落账仍由工具做）。
计数正本＝审查行 meta 的 rounds 键（活板可对账）；轮次账评论是
追加式证据，首行格式与 spec 一字不差：
「轮次：<已用>/<上限>｜事件：<打回／异议往返／改派重开>｜经手：<代号>」，
另标所属 PR 链全称（跨仓防误链，BRIEF 静态要点 8）。

M11 状态块：B 档口径（spec 参考层《协作规范》「首帖状态块」）——
正文最上方一行「> <一句话现状> ｜ 板行 <行号>」，只留叙事句＋板行
指针，结构化状态只认活板。工具维护时保留人工叙事句，机械字段
（板行指针、PR 轮次栏、叙事尾随〔板况：owner state〕段）按活板
自动刷新（by940528-sudo/muse-ops#212 之 3.1：首行不再靠人工
双写，板况派生在 mech.refresh_narrative）；缺块时插入一行
（有板行写板况、无板行默认叙事「现状见活板」）。
拼接是纯函数且幂等：已正确返回 None，调用方据此跳过写入；
写入侧（iolive）PATCH 前重读正文再拼，避免覆盖人工同期改帖。

返工（PR #43 审查 B1）：状态块识别放宽到首部区（前几行非空行内、
前置行须为机读行/「单：」声明等首部行）任一行，兼容半角竖线、
尾随额外字段、「板行 无」、空格分隔多行号；形似状态块（> 开头含
板行）但解析不准时抛 AmbiguousStatusBlock，调用方出声不盲插——
宁可不写，不插双块。ghsource/clerk 的首部判据共用本模块函数，
不另立宽松判据。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mech  # noqa: E402  板况派生（ops#212 之 3.1，纯函数）
import teamlib  # noqa: E402

ROUND_LIMIT = 3
ROUND_EVENTS = ("打回", "异议往返", "改派重开")
DEFAULT_NARRATIVE = "现状见活板"

# 状态块行：> 叙事 ｜ 板行 692（多行以 、/空格分隔）[｜ 轮次：1/3][｜ 额外字段…]
# 兼容旧式「活板行：#692」「板行 #692」、半角竖线、「板行 无」（render
# 自产形态须能认回）、尾随额外字段（保留原样不吞）；维护时统一成新式。
_BLOCK_RE = re.compile(
    r"^>\s*(?P<narrative>.+?)\s*[｜|]\s*(?:活板行|板行)\s*[:：]?\s*"
    r"(?P<ids>无|#?\d+(?:[\s、,，]+#?\d+)*)"
    r"(?:\s*[｜|]\s*轮次\s*[:：]\s*(?P<used>\d+)\s*/\s*(?P<limit>\d+))?"
    r"(?:\s*[｜|]\s*(?P<extra>.+?))?\s*$")
HEAD_LINES = 4  # 首部区：前 4 行非空行（机读行/状态块/「单：」声明所在）


class AmbiguousStatusBlock(ValueError):
    """首部有形似状态块但解析不准的行：调用方须出声跳过，不盲插。"""


def head_lines(body, limit=HEAD_LINES):
    """正文首部区非空行 -> [(原行号, 行文本)]，至多 limit 行。"""
    out = []
    for i, line in enumerate((body or "").splitlines()):
        if line.strip():
            out.append((i, line.strip()))
            if len(out) >= limit:
                break
    return out


def is_header_line(line):
    """首部行判据（机读行/「单：」声明/状态块）：状态块可出现在
    这些行之后；普通正文行之后出现的 > 引用不认作状态块。"""
    s = (line or "").strip()
    return bool(re.search(r"(?:^|[｜|])\s*(?:代次|执行人|审查者|验收人|单)\s*[:：]", s)
                or parse_block_line(s) is not None)


def parse_block_line(line):
    """单行若为状态块 -> {narrative, ids, used, extra}，否则 None。"""
    m = _BLOCK_RE.match((line or "").strip())
    if not m:
        return None
    ids = [] if m.group("ids") == "无" else \
        [int(x) for x in re.findall(r"\d+", m.group("ids"))]
    used = int(m.group("used")) if m.group("used") else None
    extra = (m.group("extra") or "").strip()
    if used is None and extra:
        # 轮次栏写在尾随字段之后时提取出来，避免维护后出现双轮次栏
        m2 = re.search(r"(?:^|[｜|])\s*轮次\s*[:：]\s*(\d+)\s*/\s*\d+\s*",
                       extra)
        if m2:
            used = int(m2.group(1))
            extra = (extra[:m2.start()] + extra[m2.end():]).strip(" ｜|")
    return {"narrative": m.group("narrative").strip(), "ids": ids,
            "used": used, "extra": extra}
_LEDGER_RE = re.compile(
    r"^轮次\s*[:：]\s*(\d+)\s*/\s*(\d+)\s*｜\s*事件\s*[:：]\s*"
    r"(打回|异议往返|改派重开)\s*｜\s*经手\s*[:：]\s*(\S+)\s*$")


def rounds_of(row):
    """审查行 meta.rounds -> int（缺失/坏值按 0，旧行无此键不误报）。"""
    try:
        return max(0, int(teamlib.parse_meta(row.get("meta", ""))
                          .get("rounds") or 0))
    except (TypeError, ValueError):
        return 0


def rounds_srcs(meta):
    """meta.rounds_src -> {来源键: 计后已用}（B2 幂等：已处理来源
    评论重放不再 +1；记计后已用供账评论失败后按原数补账）。"""
    out = {}
    for tok in (meta.get("rounds_src") or "").split(","):
        k, sep, v = tok.partition("=")
        if k.strip():
            out[k.strip()] = int(v) if sep and v.strip().isdigit() else None
    return out


def with_round_src(meta, src_key, used):
    """把来源键记入 meta.rounds_src（就地改 meta 并返回）；只留
    最近 20 个来源，防 meta 无限膨胀（更旧重放靠账 key 去重兜底）。"""
    srcs = rounds_srcs(meta)
    srcs[src_key] = used
    meta["rounds_src"] = ",".join(
        f"{k}={v}" for k, v in list(srcs.items())[-20:])
    return meta


def ledger_body(used, event, signer, repo_full, pr_no):
    """轮次账评论正文：首行 spec 格式，次行 PR 链全称；已用=2 预警、
    >=上限 耗尽落 decide 行进池（两段升级的机械标记，义务落行由 planner 另建）。"""
    lines = [f"轮次：{used}/{ROUND_LIMIT}｜事件：{event}｜经手：{signer}",
             f"所属 PR 链：by940528-sudo/{repo_full}#{pr_no}"
             f"（文员机械计数，计数正本为审查行 meta.rounds）"]
    if used == ROUND_LIMIT - 1:
        lines.append("轮次预警：已用 2 轮，文员已落池行请认领者介入调和（spec 两段升级第一段）。")
    elif used >= ROUND_LIMIT:
        lines.append("轮次预算耗尽：不再打回，落 decide 行进池裁"
                     "（spec 两段升级第二段）；文员已落 decide 池行。")
    return "\n".join(lines)


def parse_ledger(body):
    """轮次账评论 -> {used, limit, event, signer} 或 None（对账抽查用）。"""
    first = ((body or "").splitlines() or [""])[0].strip()
    m = _LEDGER_RE.match(first)
    if not m:
        return None
    return {"used": int(m.group(1)), "limit": int(m.group(2)),
            "event": m.group(3), "signer": m.group(4)}


def parse_status_block(body):
    """首部区内状态块 -> {narrative, ids, used, extra, line_no}；
    无块返回 None；形似块但解析不准（或首部多块）抛
    AmbiguousStatusBlock——调用方出声跳过，绝不盲插第二块（B1）。
    状态块须在首部区且前置非空行均为首部行（机读行/「单：」声明），
    正文深处或普通正文后的 > 引用不误认。"""
    found = None
    for pos, (i, line) in enumerate(head_lines(body)):
        cur = parse_block_line(line)
        if cur is not None:
            if found is not None:
                raise AmbiguousStatusBlock(
                    f"首部多行状态块（行 {found['line_no']} 与 {i}），不自动维护")
            found = {**cur, "line_no": i}
            continue
        if line.startswith(">") and ("板行" in line or "活板行" in line):
            raise AmbiguousStatusBlock(
                f"首部形似状态块但解析不准：{line[:80]}")
        if found is None and not is_header_line(line):
            break  # 普通正文已开始，其后引用块不再认
    return found


def render_status_block(narrative, row_ids, used=None, extra=""):
    """拼状态块行。row_ids 空 -> 「板行 无」（指针无所指时如实写，
    不编造行号）；used 为 None 或 0 时不写轮次栏（未计轮不占栏）；
    extra 为原块尾随字段，保留原样（B1）。"""
    ids = "、".join(str(int(i)) for i in row_ids) if row_ids else "无"
    line = f"> {narrative} ｜ 板行 {ids}"
    if used:
        line += f" ｜ 轮次：{used}/{ROUND_LIMIT}"
    if extra:
        line += f" ｜ {extra}"
    return line


def splice_status_block(body, row_ids, used=None, rows=None):
    """把状态块维护到与活板一致：保留人工叙事句与尾随字段，更新
    板行指针、轮次栏与叙事尾随板况段（rows 在场时按活板刷新，
    ops#212 之 3.1；rows 缺省不刷新板况，旧调用点行为不变）；
    缺块在正文最上方插入。used=None 表示本次不掌握轮次（如单据
    线程），保留块上已有轮次栏不抹。返回新正文；已与目标一致
    返回 None（幂等，调用方跳过写入）；形似块解析不准抛
    AmbiguousStatusBlock（不盲插，B1）。"""
    body = body or ""
    cur = parse_status_block(body)
    if cur is None:
        narrative = mech.refresh_narrative(DEFAULT_NARRATIVE, rows)
        block = render_status_block(narrative, row_ids, used)
        return block + "\n\n" + body if body.strip() else block + "\n"
    keep_used = cur["used"] if used is None else used
    narrative = mech.refresh_narrative(cur["narrative"], rows)
    block = render_status_block(narrative, row_ids, keep_used,
                                cur.get("extra") or "")
    lines = body.splitlines()
    if lines[cur["line_no"]].strip() == block:
        return None
    lines[cur["line_no"]] = block
    return "\n".join(lines) + ("\n" if body.endswith("\n") else "")


def pointer_ids(rows_for_ref):
    """某 ref 的板行 -> 状态块指针行号：未完行优先（按 id 升序），
    全 done 时指最后一行（关单后指针仍有所指）；无行返回 []。"""
    rows = sorted(rows_for_ref, key=lambda r: r["id"])
    live = [r["id"] for r in rows if r["state"] != "done"]
    if live:
        return live
    return [rows[-1]["id"]] if rows else []
