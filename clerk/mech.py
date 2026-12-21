#!/usr/bin/env python3
"""mech — 文员机械化纯函数（板行 1187；四账合并落地）。

出处：by940528-sudo/muse-ops#211 之 2.5（轻单 1/3 抽查哈希判定）、
by940528-sudo/muse-ops#212 之 3.1（状态块首行按板行自动刷新，板况
派生在此、拼接在 bookkeep）与 3.5（复盘计数校验报告）。

三件全挂 clerk 定时轮询扫描（reconcile_scan），不依赖事件触发——与
clerk 只留轮询（by940528-sudo/muse-ops#209，PR #59 已合入）同向：
输入只吃 gh.xrepo 快照已有面（muse-ops 开放单评论、已关闭单列表），
不新增 API 调用。本模块只做纯判定/拼装，落行与评论动作在 clerk
reconciler，写入在 apply（既有 row/comment 载荷，幂等键同口径）。
"""
import hashlib
import re
from datetime import datetime, timedelta, timezone

# 轻单交件标记：执行人自审后在单内交件评论写明「轻单交件」一行，
# 文员轮询判读后回判定评论（抽中与否以文员判定为准）；判定评论
# 本身含「轻单抽查判定」，判读时排除防自触发。引用/代码块内不认。
LIGHT_DELIVERY_MARK = "轻单交件"
LIGHT_VERDICT_MARK = "轻单抽查判定"
# 只判本机制上线后的交件评论，存量轻单不回扫（与评论捕手 T0 同法）。
LIGHT_T0 = 1797071400  # 2026-12-12 19:30 JST


def light_hash(repo, number):
    """单号哈希：sha256("<仓短名>#<单号>") 全值。仓名入哈希防跨仓
    同号单抽样结果恒同；算法写死在此，任何人可复算核对。"""
    return int(hashlib.sha256(f"{repo}#{int(number)}".encode()).hexdigest(), 16)


def light_sampled(repo, number):
    """轻单 1/3 抽查机械判定：哈希 mod 3 == 0 为抽中（裁定口径）。"""
    return light_hash(repo, number) % 3 == 0


def _visible_lines(body):
    out, fence = [], False
    for line in (body or "").splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            fence = not fence
            continue
        if fence or s.startswith(">"):
            continue
        out.append(s)
    return out


def is_light_delivery(body):
    """评论是否为轻单交件声明（文员判定评论与引用/代码块不算）。"""
    for s in _visible_lines(body):
        if LIGHT_VERDICT_MARK in s:
            continue
        if LIGHT_DELIVERY_MARK in s:
            return True
    return False


def light_verdict_body(repo, number, sampled):
    """文员判定评论正文：写明抽中与否与复算口径，交件时序以此为准。"""
    h = light_hash(repo, number)
    head = (f"[clerk] {LIGHT_VERDICT_MARK}：by940528-sudo/{repo}#{number} "
            f"sha256(\"{repo}#{number}\") mod 3 = {h % 3}")
    if sampled:
        return (head + "，抽中。已落池行请认领者核证据关单（交件人涉事排除），"
                "执行人不自关（by940528-sudo/muse-ops#211 之 2.5）。")
    return (head + "，未抽中。执行人可自关并在单内留痕"
            "（by940528-sudo/muse-ops#211 之 2.5）。")


# ---------- 3.1 状态块首行：板况派生（拼接在 bookkeep） ----------

_BOARD_SITUATION_RE = re.compile(r"\s*〔板况：[^〕]*〕\s*$")


def _situation_clean(text, limit=48):
    """板况段内嵌文本清洗：去会破状态块解析的分隔符并截断。"""
    t = re.sub(r"[\s｜|〕]+", " ", str(text or "")).strip()
    return t[:limit] + ("…" if len(t) > limit else "")


def _row_situation(r):
    part = f"{r.get('owner') or '?'} {r.get('state') or '?'}"
    waits = []
    for b in r.get("blocked_by") or []:
        waits.append(f"#{b}" if str(b).isdigit()
                     else _situation_clean(b, 24))
    if waits:
        part += "·等" + ",".join(waits)
    meta = r.get("_meta") or {}
    extras = []
    until = str(meta.get("expected_wait_until") or "").strip()
    # 坏值不呈现：epoch 只认合理区间（1970..2100），超界/溢出静默丢弃，
    # 一行坏 meta 不得打断文员轮次（fail-closed）。
    if until.isdigit() and 0 < int(until) <= 4102444800:
        try:
            when = datetime.fromtimestamp(
                int(until), timezone(timedelta(hours=9)))
        except (OverflowError, OSError, ValueError):
            when = None
        if when is not None:
            extras.append("预期等待至 " + when.strftime("%m-%d %H:%M JST"))
    stage = _situation_clean(meta.get("progress_stage"), 32)
    done = str(meta.get("progress_done") or "").strip()
    total = str(meta.get("progress_total") or "").strip()
    if not done.isdigit():
        done = ""
    if not total.isdigit():
        total = ""
    if stage or done:
        count = f" {done}/{total}" if done and total else ""
        extras.append(("进度 " + stage + count).strip())
    if extras:
        part += f"（{'；'.join(extras)}）"
    nxt = _situation_clean(r.get("next"))
    if nxt:
        part += f"·下一步：{nxt}"
    return part


def board_situation(rows_for_ref):
    """板行集合 -> 板况短语：未完行优先（id 升序）逐行
    「owner state[·等#前置][（预期等待至…；进度…）][·下一步：…]」，
    全 done 写「已 done」；无行返回空串。展示值由活板同一事实派生
    （EXP-0012），不抄人工叙事。等谁、预期等待、进度与下一步必须上
    单面：只写 owner/state 时，被 blocked_by 卡住的 pool ready 与可
    认领行在单面无区别、doing 的进度/next 也不回写，单面静默被误读
    为停滞；此处只呈现板面字段不作判读，静默判据仍归
    boardactivity。"""
    rows = sorted(rows_for_ref or [], key=lambda r: r["id"])
    live = [r for r in rows if r.get("state") != "done"]
    if live:
        return "、".join(_row_situation(r) for r in live)
    return "已 done" if rows else ""


def refresh_narrative(narrative, rows_for_ref):
    """状态块叙事刷新：保留人工叙事句，尾随机械板况段〔板况：…〕
    按活板现算替换（旧段先剥，不叠加）；叙事为空或默认句时只写
    板况。无板行时原样返回（指针无所指不编造）。"""
    situation = board_situation(rows_for_ref)
    if not situation:
        return narrative
    base = _BOARD_SITUATION_RE.sub("", (narrative or "").strip()).strip()
    if re.fullmatch(r"板况：.*", base):
        base = ""  # 缺块插入写的纯机械叙事整段剥掉，不当人工叙事保留
    if not base or base == "现状见活板":
        return f"板况：{situation}"
    return f"{base}〔板况：{situation}〕"


# ---------- 3.5 复盘计数校验 ----------

# 一档复盘自关结构化行（《裁决授权》复盘核定）：正文头一行
# 「归口：<常驻问题>｜计数增量：+1｜证据指针：<指针>」，可选
# 「计数至：<累计值>」供算术校验（前累计＋增量＝计数至）。
_RECAP_KEYS = ("归口", "计数增量", "证据指针", "计数至")


def parse_recap_header(body):
    """正文头结构化行 -> {归口, 计数增量(原文), 证据指针, 计数至(原文)}；
    无复盘结构化行返回 None。只认前几行非空行内含「计数增量」的行，
    字段以 ｜ 分隔、键值以 ：分隔；形似（有计数增量无归口）也返回
    并由校验报异常，不静默放过。"""
    seen = 0
    for line in (body or "").splitlines():
        s = line.strip().lstrip(">").strip()
        if not s:
            continue
        seen += 1
        if seen > 6:
            break
        if "计数增量" not in s:
            continue
        out = {k: "" for k in _RECAP_KEYS}
        for seg in re.split(r"[｜|]", s):
            m = re.match(r"\s*(归口|计数增量|证据指针|计数至)\s*[:：]\s*(.*?)\s*$",
                         seg)
            if m:
                out[m.group(1)] = m.group(2).strip()
        return out
    return None


def _parse_int(text):
    m = re.fullmatch(r"([+-]?\d+)", (text or "").strip())
    return int(m.group(1)) if m else None


def recap_report(items):
    """复盘计数校验报告（纯函数）：items 为 [{number, body, closed_at}]
    （muse-ops 已关闭单快照面）。逐单校验结构化行，异常清单与
    按归口累计一并返回，异常落池行处置（3.5）。

    校验项：归口非空、计数增量为正整数、证据指针非空、同证据
    指针不重复计数（防双计）、声明计数至时算术一致——快照窗内
    同归口上一单的计数至＋本单增量＝本单计数至（窗内首单无前值
    可核，只查计数至不小于增量，不拿窗内累计冒充全量累计误报）。
    无结构化行的单不计入 checked。

    锚点（last_declared）推进口径，防一单坏数据级联误报下一单：
    增量可信且有锚点时，计数至缺失/非正整数以「前锚点＋增量」
    推定推进（计数至本为可选，缺失不报异常）；增量不可信且无
    可解析计数至时锚点失效断链，下一单声明计数至只做不小于
    本单增量的健全性检查并重锚，不拿断链前的旧锚点查算术；
    计数至可解析（正整数）时无论增量好坏都以声明值（重）锚定，
    异常只报在坏单本身。"""
    anomalies, totals, evidence_seen, last_declared = [], {}, {}, {}
    inferred = set()  # 锚点为推定值（前锚点＋增量）的归口，报异常时注明
    checked = 0
    parsed = []
    for it in items or []:
        hdr = parse_recap_header(it.get("body") or "")
        if hdr is None:
            continue
        parsed.append((it.get("number"), hdr, it.get("closed_at") or ""))
    for number, hdr, _closed in sorted(parsed, key=lambda x: (x[2] or "9999", x[0] or 0)):  # 按关闭时序链式校验，closed_at 缺失回退单号序
        checked += 1
        problems = []
        home = hdr["归口"]
        inc = _parse_int(hdr["计数增量"])
        if not home:
            problems.append("归口为空")
        if inc is None or inc <= 0:
            problems.append(f"计数增量非正整数（{hdr['计数增量']!r}）")
        if not hdr["证据指针"]:
            problems.append("证据指针为空")
        elif hdr["证据指针"] in evidence_seen:
            problems.append(
                f"证据指针与 muse-ops#{evidence_seen[hdr['证据指针']]} "
                "重复，疑双计")
        else:
            evidence_seen[hdr["证据指针"]] = number
        if home:
            declared = _parse_int(hdr["计数至"]) if hdr["计数至"] else None
            if hdr["计数至"] and (declared is None or declared <= 0):
                problems.append(f"计数至非正整数（{hdr['计数至']!r}）")
                declared = None
            if inc is not None and inc > 0:
                totals[home] = totals.get(home, 0) + inc
                prev = last_declared.get(home)
                if declared is not None:
                    if prev is not None and declared != prev + inc:
                        mark = "（推定）" if home in inferred else ""
                        problems.append(
                            f"计数算术不符：归口「{home}」前计数至{mark} "
                            f"{prev}＋增量 {inc} 应为 {prev + inc}，"
                            f"声明计数至 {declared}")
                    elif prev is None and declared < inc:
                        problems.append(
                            f"计数算术不符：计数至 {declared} 小于"
                            f"本单增量 {inc}")
                    last_declared[home] = declared
                    inferred.discard(home)
                elif prev is not None:
                    # 计数至缺失/写坏但增量可信：推定推进锚点，
                    # 下一单不因本单无声明被级联误报。
                    last_declared[home] = prev + inc
                    inferred.add(home)
                # 无锚点且无声明：保持无锚点，下一声明重锚。
            elif declared is not None:
                last_declared[home] = declared  # 增量坏以声明值阻断级联
                inferred.discard(home)
            else:
                # 增量与计数至都不可信：断链失效旧锚点，
                # 下一单声明重锚、不查断链前算术。
                last_declared.pop(home, None)
                inferred.discard(home)
        if problems:
            anomalies.append({"number": number, "home": home,
                              "problems": problems})
    return {"checked": checked, "anomalies": anomalies, "totals": totals}
