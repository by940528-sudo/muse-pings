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
指针，结构化状态只认活板。工具维护时保留人工叙事句原样，只更新
机械字段（板行指针、PR 轮次栏）；缺块时插入一行默认叙事
「现状见活板」（人工随后可改叙事句，工具永不覆盖已有人话）。
拼接是纯函数且幂等：已正确返回 None，调用方据此跳过写入；
写入侧（iolive）PATCH 前重读正文再拼，避免覆盖人工同期改帖。
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import teamlib  # noqa: E402

ROUND_LIMIT = 3
ROUND_EVENTS = ("打回", "异议往返", "改派重开")
DEFAULT_NARRATIVE = "现状见活板"

# 状态块行：> 叙事 ｜ 板行 692（多行以 、分隔）[｜ 轮次：1/3]
# 兼容旧式「活板行：#692」「板行 #692」写法，维护时统一成新式。
_BLOCK_RE = re.compile(
    r"^>\s*(?P<narrative>.+?)\s*｜\s*(?:活板行|板行)\s*[:：]?\s*"
    r"(?P<ids>#?\d+(?:\s*[、,，]\s*#?\d+)*)"
    r"(?:\s*｜\s*轮次\s*[:：]\s*(?P<used>\d+)\s*/\s*(?P<limit>\d+))?"
    r"\s*$")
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


def ledger_body(used, event, signer, repo_full, pr_no):
    """轮次账评论正文：首行 spec 格式，次行 PR 链全称；已用=2 预警、
    >=上限 耗尽升值日（两段升级的机械标记，义务落行由 planner 另建）。"""
    lines = [f"轮次：{used}/{ROUND_LIMIT}｜事件：{event}｜经手：{signer}",
             f"所属 PR 链：by940528-sudo/{repo_full}#{pr_no}"
             f"（文员机械计数，计数正本为审查行 meta.rounds）"]
    if used == ROUND_LIMIT - 1:
        lines.append("轮次预警：已用 2 轮，值日介入调和（spec 两段升级第一段）。")
    elif used >= ROUND_LIMIT:
        lines.append("轮次预算耗尽：不再打回，升值日裁（spec 两段升级第二段）；"
                     "文员已落池行给值日。")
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
    """正文首个非空行若为状态块 -> {narrative, ids, used, line_no}，
    否则 None。只认首行（spec：正文最上方固定一行），正文深处的
    引用块不误认。"""
    for i, line in enumerate((body or "").splitlines()):
        if not line.strip():
            continue
        m = _BLOCK_RE.match(line.strip())
        if not m:
            return None
        ids = [int(x) for x in re.findall(r"\d+", m.group("ids"))]
        return {"narrative": m.group("narrative").strip(), "ids": ids,
                "used": int(m.group("used")) if m.group("used") else None,
                "line_no": i}
    return None


def render_status_block(narrative, row_ids, used=None):
    """拼状态块行。row_ids 空 -> 「板行 无」（指针无所指时如实写，
    不编造行号）；used 为 None 或 0 时不写轮次栏（未计轮不占栏）。"""
    ids = "、".join(str(int(i)) for i in row_ids) if row_ids else "无"
    line = f"> {narrative} ｜ 板行 {ids}"
    if used:
        line += f" ｜ 轮次：{used}/{ROUND_LIMIT}"
    return line


def splice_status_block(body, row_ids, used=None):
    """把状态块维护到与活板一致：保留人工叙事句，只更新板行指针
    与轮次栏；缺块在正文最上方插入（默认叙事）。used=None 表示
    本次不掌握轮次（如单据线程），保留块上已有轮次栏不抹。
    返回新正文；已与目标一致返回 None（幂等，调用方跳过写入）。"""
    body = body or ""
    cur = parse_status_block(body)
    if cur is None:
        block = render_status_block(DEFAULT_NARRATIVE, row_ids, used)
        return block + "\n\n" + body if body.strip() else block + "\n"
    keep_used = cur["used"] if used is None else used
    block = render_status_block(cur["narrative"], row_ids, keep_used)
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
