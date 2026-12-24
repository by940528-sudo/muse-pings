#!/usr/bin/env python3
"""boardactivity — 实质板面活动判据单点（判据层，ops#650 板行 4698）。

stale_entity/stale_unblocked 静默起算与解除阻塞落痕同住一处：判据
substantive_activity_at 只认机读落痕时刻（created_at、unblocked_at
与 doing 行的 claimed_at/dispatched/progress_at），落痕侧 stamp_unblocked/
gate_unblocked 写 unblocked_at，两侧口径不许分家。原住 teamlib，
因 teamlib 灰名单只许缩（mech-gates）移出成小模块；teamlib 的
行解析/终结判据仍为单点，本模块只组合不复刻。
"""
import re

import teamlib


def _meta_epoch(meta, key):
    v = str((meta or {}).get(key) or "").strip()
    return int(v) if v.isdigit() else 0


def substantive_activity_at(row, by_id=None, archived_ids=()):
    """活行最近一次实质板面活动时刻（epoch），无可靠记录返回 0。

    stale_entity 静默起算基准（出处见 rules.registry）：长阻塞
    单的静默是预期等待，解除
    阻塞/认领/派工/进度之后单据 updated_at 仍停在阻塞前，只看
    单据时刻会在刚解除、刚认领时误报久未更新；同理派生/指名
    ready 行刚落行（推进义务刚有着落）时单据 updated_at 仍停在
    落行前，只看单据时刻会在新建数分钟后误报。只认机器落痕的
    实质活动时刻——meta created_at（一切落行路径机械落、
    teamlib.with_origin_meta 单点，
    不可被 note/lease 刷新，创建后静默满阈值照报、不掩盖真
    静默）、meta unblocked_at（回收自动解除/gate 撤空门控时
    落）、doing 行的 claimed_at/dispatched/progress_at；明确
    不认行 updated、lease_until 与 note 类刷新（任意触碰都能
    刷，认了会掩盖真静默）。ready 行不认 claimed_at/dispatched/progress_at：
    那是上一手残留，现行未认领状态下不构成活动。blocked_by
    尚在但前置已全终结（回收未及清板）时，解除时刻取最晚
    前置终结行的 updated 近似；前置被取代（链式解除）或已
    归档时时刻不可靠，不取、等回收落 unblocked_at。"""
    row = row or {}
    meta = teamlib.parse_meta(row.get("meta") or "")
    cands = [_meta_epoch(meta, "created_at"),
             _meta_epoch(meta, "unblocked_at")]
    bb = row.get("blocked_by") or []
    if bb and by_id is not None and teamlib.blocked_resolved(
            bb, by_id, archived_ids):
        preds = [by_id.get(b) for b in bb if isinstance(b, int)]
        if len(preds) == len(bb) and all(
                p is not None and teamlib.dependency_terminal(p)
                and teamlib.superseded_by_id(p) is None for p in preds):
            cands.append(max((int(p.get("updated") or 0)
                              for p in preds), default=0))
    if row.get("state") == "doing":
        cands.append(_meta_epoch(meta, "claimed_at"))
        cands.append(teamlib.dispatched_ts(row))
        prog = teamlib.row_progress(row)
        if prog:
            cands.append(prog["at"])
    return max(cands)
ORIGIN_CHECK_SRC_PREFIX = "origin-check:"


def is_origin_check_row(row):
    """文员 origin 机读头检查行：kind=check 且 src 带
    origin-check: 前缀。机制自造催补载体，非实质工作行
    （出处见 rules.registry）。"""
    row = row or {}
    return (row.get("kind") == "check"
            and str(row.get("src") or "").startswith(
                ORIGIN_CHECK_SRC_PREFIX))


def is_clerk_check_row(row):
    """文员机制检查行同种检测单点：origin 检查/B 级提议/静默/
    无板行检出四类文员自造义务载体，已有行级生命周期（自动
    销行/行级静默检出），不算单据实质行。stale_entity 若把
    它们算可行动行，实质工作行全阻塞的单会被误报非阻塞
    久未更新、再叠一张归因行（出处与实证见 rules.registry）。
    巡查机制行另有 teamlib.is_patrol_row，不并入本判据。"""
    return (is_origin_check_row(row)
            or teamlib.is_b_proposal_row(row)
            or teamlib.is_silence_row(row)
            or teamlib.is_norow_check_row(row))


def stamp_unblocked(row, t):
    """回收自动解除阻塞时落 meta unblocked_at（done 行不落）。

    stale_entity 静默起算认此机读时刻，不认 updated（note/lease
    刷新同刷 updated，认了会掩盖真静默）。"""
    if row["state"] != "done":
        meta = teamlib.parse_meta(row.get("meta") or "")
        meta["unblocked_at"] = str(t)
        row["meta"] = teamlib.fmt_meta(meta)


def gate_unblocked(meta, was_blocked, blocked, t):
    """gate 撤空门控即解除、落 unblocked_at（同回收自动解除）；
    gate 后仍有门控则清旧值，防旧解除时刻在下一段阻塞里冒充活动。"""
    if was_blocked and not blocked:
        meta["unblocked_at"] = str(t)
    elif blocked:
        meta.pop("unblocked_at", None)


def stale_baseline(updated, rows, by_id, archived_ids, now):
    """返回 (board_activity_at, 静默起算)：逐可行动行起算
    max(单据 updated_at, 该行解锁时刻 teamlib.unblocked_since
    ——含归档前置/superseded 链末端/cancel，ops#668 板行 4716，
    与实质板面活动 substantive_activity_at 取大)，对象起算取
    各行最早一段（ops#650 板行 4698＋ops#668 合并口径）：刚
    解锁/刚认领派工的行不掩盖早已可行动行的真静默，全部可
    行动行刚解锁/刚活动未满阈值不报；解除后久未认领、doing
    认领后久无进度/单据更新则起算照样超阈值照报。无可行动
    行（无行单/仅检查行/全终结）以 updated_at 起算、活动 0，
    维持原口径不漏报。board_activity_at 为各行解锁/活动候选
    最大值（披露用）。未来时刻是坏数据，不作起算/活动（不换
    无限宽限）。"""
    activity, segments = stale_segments(
        updated, rows, by_id, archived_ids, now)
    return activity, min((seg for _, seg in segments),
                         default=updated)


def stale_segments(updated, rows, by_id, archived_ids, now):
    """逐可行动行静默段 [(行号, 起算时刻)] 与活动最大值。"""
    activity, segments = 0, []
    for r in rows:
        cand = max(
            substantive_activity_at(r, by_id, archived_ids),
            teamlib.unblocked_since(
                r.get("blocked_by") or [], by_id,
                archived_ids) or 0)
        if cand > now:
            cand = 0
        activity = max(activity, cand)
        segments.append((r.get("id"), max(updated, cand)))
    return activity, segments


def gate_waiting(row, by_id=None, archived_ids=()):
    """行是否在门控等待：blocked_by 非空且未全解（判解单点
    teamlib.blocked_resolved，含 superseded 链/cancel/归档；
    文本门控与悬空号永不自动解、照算等待，悬空另有检出不
    掩盖）。by_id 缺省时整数前置无从核终结、按未解计——
    调用方有板面上下文必须传 by_id/archived_ids。"""
    bb = (row or {}).get("blocked_by") or []
    return bool(bb) and not teamlib.blocked_resolved(
        bb, by_id or {}, archived_ids)


def gate_resume_at(row, by_id=None, archived_ids=(), now=None):
    """门控等待的活动钟恢复时刻：仍在等待返回 None；已解锁
    返回 max(前置终结时刻, meta unblocked_at 落痕)——回收
    清 blocked_by 后靠落痕、未清时靠终结时刻。无门控历史
    返回 0（无宽限）。未来时刻是坏数据、不换豁免：传 now
    时超 now 的候选剔除。"""
    row = row or {}
    if gate_waiting(row, by_id, archived_ids):
        return None
    cand = [teamlib.unblocked_since(
        row.get("blocked_by") or [], by_id or {},
        archived_ids) or 0,
        _meta_epoch(teamlib.parse_meta(row.get("meta") or ""),
                    "unblocked_at")]
    if now is not None:
        cand = [c for c in cand if c <= now]
    return max(cand) if cand else 0


def activity_finding(row, now, by_id, archived_ids, dispatch_cap):
    """doing 行施工活动检出类别（出处见 rules.registry）：
    门控等待与裁定背书预期等待（expected_wait 未到期，含 hold 的 dispatch_stale 缺口）期间 dispatch_stale/lease_expired 全停；解锁后
    派单上限自 max(dispatched, 解锁) 计、租约检出须满解锁
    +T1 宽限。返回 (类别, since) 或 None。"""
    if expected_wait_active(row, now):
        return None
    resume = gate_resume_at(row, by_id, archived_ids, now=now)
    if resume is None:
        return None
    dts = teamlib.dispatched_ts(row)
    if dts and now - max(dts, resume) > dispatch_cap:
        return "dispatch_stale", dts
    if row.get("lease_until") and row["lease_until"] < now \
            and now - resume > teamlib.T1_SEC and not (
                dts and now - max(dts, resume) <= dispatch_cap):
        return "lease_expired", row["lease_until"]
    return None


def progress_stall(row, now, by_id=None, archived_ids=()):
    """进度停滞判读（teamlib.progress_stall 转调本单点）：
    doing＋派单标记＋进度指针，基准 max(dispatched,
    progress_at, 解锁时刻) 超阈值返回停滞 dict，否则 None。
    held、门控等待与预期等待未到期（expected_wait_active，
    双件登记不依赖 hold）豁免；派单超
    保护期由 dispatch_stale 承接不双报。"""
    row = row or {}
    if row.get("state") != "doing" or teamlib.is_held(row) \
            or expected_wait_active(row, now):
        return None
    resume = gate_resume_at(row, by_id, archived_ids, now=now)
    if resume is None:
        return None
    dts = teamlib.dispatched_ts(row)
    prog = teamlib.row_progress(row)
    if not dts or prog is None:
        return None
    if now - max(dts, resume) > teamlib.DISPATCH_PROTECT_SEC:
        return None
    last_at = max(dts, prog["at"], resume)
    if now - last_at <= teamlib.PROGRESS_STALL_SEC:
        return None
    return {"last_at": last_at, "age_sec": now - last_at,
            "pointer": prog["pointer"], "stage": prog["stage"],
            "done": prog["done"], "total": prog["total"]}


def expected_wait(row):
    """裁定背书预期等待机读呈现（出处见 PR 正文）：行 meta
    expected_wait_until（到期 epoch）＋
    expected_wait_evidence（裁定证据 http(s) 链接）双齐
    才成立，返回 (until, evidence)；缺一/坏值返回 None
    （不抑制、照常检出，防无出处等待掩盖停滞）。不要求
    hold（出处见 rules.registry）：双件本身含到期与裁定证据，
    note 登记不写 hold，旧 held 前置使已登记行仍被巡查
    逐轮报停滞；hold+双件存量行行为不变。登记入口
    team note --wait-until/--wait-evidence。"""
    meta = teamlib.parse_meta((row or {}).get("meta") or "")
    until = str(meta.get("expected_wait_until") or "").strip()
    ev = str(meta.get("expected_wait_evidence") or "").strip()
    if not until.isdigit() or int(until) <= 0:
        return None
    if not ev.startswith(("http://", "https://")):
        return None
    return int(until), ev


# 跨 ref 预期等待承接（出处见 rules.registry）：等待行挂他单 ref、
# 双件齐全且题内/证据写明到期处置本单时，本单无同 ref 实质行不是
# 裸挂，不报无实质行久未更新。强信号任一命中：题内显式仓引用与
# 本单一致（teamlib.title_ref_mentions 单点）、双件证据链接指向
# 本单、裸号带关闭/处置语境且裸号与等待行自身 ref 号不同。
# 前置门取严防掩盖真静默：只认活实质行（排除巡查/文员机制行）、
# 双件齐全（缺一不认，到期由 expected_wait_expired 落 decide）、
# ref 与本单不同；普通提及他单号、异仓同号引用不认。裸「关」
# 不进处置词表窗口匹配（关注/关于/相关等普通提及不认），只认
# 「关」紧贴裸号的动词形态，前置排除相关/有关/无关/开关，
# 后置要求「关」后不接汉字复合词。
_CROSS_WAIT_DISPOSITION = "关闭|关单|关掉|处置|收口|核销"


def cross_ref_wait_rows(rows, ref):
    """跨 ref 预期等待承接行清单（判据见上注，出处见
    rules.registry）：ref 不同于本单、双件齐全、强信号指向
    本单的活实质行；自有可行动行静默时调用方照报。"""
    parsed = teamlib.parse_ref(ref or "")
    if not parsed:
        return []
    short, num = parsed
    bare = r"(?<![A-Za-z0-9_-])#" + str(num) + r"(?!\d)"
    bare_re = re.compile(
        r"(?:" + _CROSS_WAIT_DISPOSITION + r")[^#\d，。；;]{0,6}"
        + bare
        + r"|" + bare
        + r"[^，。；;]{0,8}(?:" + _CROSS_WAIT_DISPOSITION + r")"
        # 裸「关」只认紧贴裸号形态，见上注。
        + r"|(?<![相有无开])关\s*" + bare
        + r"|" + bare + r"\s*关(?:(?=可否|了)|(?![\u4e00-\u9fff]))")
    out = []
    for r in rows or ():
        if r.get("virtual") or teamlib.dependency_terminal(r):
            continue
        if teamlib.is_patrol_row(r) or is_clerk_check_row(r):
            continue
        own = teamlib.parse_ref(r.get("ref") or "")
        if own == parsed:
            continue
        ew = expected_wait(r)
        if not ew:
            continue
        title = r.get("title") or ""
        if any(s == short and n == num
               for s, n, _raw in teamlib.title_ref_mentions(title)):
            out.append(r)
            continue
        if teamlib.parse_ref(ew[1]) == parsed:
            out.append(r)
            continue
        if own and own[1] != num and bare_re.search(title):
            out.append(r)
    return out


def expected_wait_active(row, now):
    """预期等待未到期（now < until）：活动检出/回收抑制
    （progress_stalled/owner_silent/dispatch_stale/
    lease_expired/stale_unblocked/blocker_idle/租约回收/
    SLA；blocker_idle 认 blocker 行或等待行任一端双件）。"""
    ew = expected_wait(row)
    return bool(ew and now < ew[0])


def covers_refs(row):
    """行 meta covers_refs 机读覆盖的其它 ref 列表（归一去重）。

    一行只有一个 ref 列：正本单的预期等待行同时覆盖同件重复单
    时，覆盖关系此前只能写进标题散文，stale_entity 逐 ref 派生
    看不见、把已被等待覆盖的重复单误报久未更新。登记入口
    team add/note
    --covers-ref，判据消费见 covered_by_expected_wait。坏值
    （认不出的 ref）不认、不换豁免。"""
    meta = teamlib.parse_meta((row or {}).get("meta") or "")
    out = []
    for part in str(meta.get("covers_refs") or "").split(","):
        ref = teamlib.normalize_ref(part.strip())
        if ref and teamlib.parse_ref(ref) and ref not in out:
            out.append(ref)
    return out


def note_covers_refs(meta, value, error):
    """team add/note --covers-ref 登记校验＋落 meta：逗号分隔
    ref 逐个归一校验，空串清除，None 不动。"""
    if value is None:
        return meta
    refs = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        ref = teamlib.normalize_ref(part)
        if not ref or not teamlib.parse_ref(ref):
            raise error(f"--covers-ref 非法：{part!r}（须为 ref，"
                        "如 sw#101，多值逗号分隔；空串清除）")
        if ref not in refs:
            refs.append(ref)
    if refs:
        meta["covers_refs"] = ",".join(refs)
    else:
        meta.pop("covers_refs", None)
    return meta


def covered_by_expected_wait(rows, ref):
    """ref 是否被某活行的预期等待跨 ref 覆盖：活行（非终结、
    非 virtual）expected_wait 双件齐全且 covers_refs 含 ref。
    双件齐全即抑制 stale_entity（同 _row_blocked 口径：到期由
    expected_wait_expired decide 承接，不双报）；双件缺一/
    坏值或覆盖行已终结照常检出，不让散文覆盖换豁免。"""
    want = teamlib.normalize_ref(ref or "")
    if not want:
        return False
    for r in rows or ():
        if r.get("virtual") or teamlib.dependency_terminal(r):
            continue
        if expected_wait(r) and want in covers_refs(r):
            return True
    return False


def other_covers_registration(row, me, covers_only):
    """他人行 covers_refs 补登记判据：仅带 --covers-ref、行
    ready、尚无 covers_refs、且非本人行时许纯新增登记（同
    other_wait_registration 口径）；已有覆盖的改/清仍只许行主。"""
    if not covers_only or (row or {}).get("owner") == me:
        return False
    if row.get("state") != "ready":
        return False
    return not covers_refs(row)


def expected_wait_expired(row, now):
    """到期未终结返回 (until, evidence)，否则 None；
    teamgraph 据此报 expected_wait_expired、patrol 落
    pool decide 再裁（不逐轮派生停滞检查行催 owner）。"""
    if (row or {}).get("state") == "done":
        return None
    ew = expected_wait(row)
    return ew if ew and now >= ew[0] else None


# 外部等待标题形态（出处见 rules.registry）：标题自带等外部
# 裁定/事件/样本/空间宿主处置义务却无行号可挂 blocked_by，
# 落行时不机读表达预期等待，行以裸 ready 存在、patrol 按
# 久未动误检并繁殖归因行。形态取窄：回指标记/带回主聊天
# 请用户定/经bai0转达/空间宿主处置，或「待…发生后」一类
# 未来条件、或「到期动作：」散文声明；普通提及等待或空间
# 宿主的工具活不触发。回指义务按职能认不按括号认：标题以
# 「回指」起头（无括号形态亦同）为转达义务，其可
# 行动性取决于被回指事项的前置（审查/合入/裁定），无机读
# 依赖则解锁事件无从派生给行主、静默钟自落行起算。bai0
# 名下行标题自述「待池审/待合入/合入后收口」同理：bai0 行
# 是转达/裁定面不是实施面，自述待审查即声明前置未完，须挂
# blocked_by 或登记预期等待（实施行标题述及待池审不受此限）。
# 判据与 expected_wait 同住本模块（预期等待单点），
# stuckloop 已达体量上限不进。
_EXTERNAL_WAIT_TITLE_RE = re.compile(
    r"^\s*\[?\s*回指|\[回指\s*bai0[^\]]*\]"
    r"|带回主聊天请用户定|请bai0带回主聊天"
    r"|经bai0转达|空间宿主处置"
    r"|待[^，。；]{0,24}(?:发生后|出现后|到达后|齐备后|就绪后)"
    r"|到期动作\s*[：:]"
    r"|(?:待|等)用户[^，。；]{0,16}(?:验收|实测|确认)"
    r"|用户[^，。；]{0,8}实测(?:事项|验收|后)"
    r"|expected_wait(_until)?\s*(?:至|到|=|：|:)"
    r"|预期等待\s*(?:至|到|：|:)"
    r"|升级(?:主聊天|bai0)[^，。；]{0,8}定[^，。；]{0,8}(?:路径|执行)")
_BAI0_PENDING_REVIEW_RE = re.compile(
    r"待池审|待合入|合入后(?:收口|回指|关单)")


def add_title_wait_guard(title, blocked_by, wait_until, owner=""):
    """team add 外部等待形态门（出处见 rules.registry）：
    标题声明等外部裁定/事件/处置却无机读依赖表达
    （blocked_by 或预期等待双件）时返回拒绝文案，否则
    None。与 stuckloop 的 note_next_wait_guard 同口径：
    散文等待巡查看不见。"""
    if not title:
        return None
    if not _EXTERNAL_WAIT_TITLE_RE.search(title) and not (
            owner == "bai0"
            and _BAI0_PENDING_REVIEW_RE.search(title)):
        return None
    if blocked_by or wait_until:
        return None
    return ("标题呈外部等待形态（回指/经bai0转达/空间宿主处置/"
            "待事件发生/bai0名下待池审待合入/到期动作散文/"
            "expected_wait字面散文）"
            "但无机读依赖表达：请三选一——"
            "add 同给 --wait-until <epoch> --wait-evidence <证据链接> "
            "登记预期等待（等谁/等什么/到期动作写进标题或证据帖）、"
            "--blocked-by 挂前置行、或改标题写清现在能独立办的动作；"
            "裸 ready 等待行会被 patrol 按久未动误检并繁殖归因行")


# 点名 bai0 入口门类别：owner=bai0 且落行人非 bai0 本人时必须
# 以 --bai0-reason 写明非 bai0 不可类别，类别存 meta 留痕供
# 审计；写不出类别即非 bai0 不可不成立，改 pool decide 或
# 自办。bai0 自派不带类别不经本门；带类别则无论落行人是谁
# 都须在合法值域内，落盘前拒（非法类别存 meta 会污染审计，
# 落行后 print 查本表亦会 KeyError）。本模块未达体量上限，
# 门逻辑住此、team 只留接线（team 灰名单只许缩不许增）。
BAI0_REASONS = {
    "user-action": "需用户本人操作",
    "relay": "转达许可（须 bai0 转达或以 bai0 名义发声）",
    "human-confirm": "已池裁须真人确认",
    "user-direct": "用户亲裁转交",
    "milestone": "里程碑落点",
    "rule-change": "规矩变更（bai0 专属口径）",
    "self-channel": "本人通道（bai0 本机/凭据/authored 返工/广播份额）",
}


_BAI0_CLOSURE_TITLE_RE = re.compile(
    r"^\s*\[(?:合入)?收口\]")
_BAI0_ACCEPTANCE_TITLE_RE = re.compile(
    r"^\s*\[(?:合入)?收口待验收\]")


def is_bai0_closure_row(title, kind):
    """合入收口核查形态：[收口]/[合入收口] 前缀，或 kind=check
    且标题含收口。此类核查谁都能做、非 bai0 不可不成立，
    落 bai0 后无人能销。仅 [收口待验收] 前缀形态除外
    （用户实测是 bai0 转达面）；标题别处含验收字样不豁免。"""
    title = title or ""
    if _BAI0_ACCEPTANCE_TITLE_RE.search(title):
        return False
    return bool(_BAI0_CLOSURE_TITLE_RE.search(title)) or (
        kind == "check" and "收口" in title)


def add_bai0_reason_guard(me, owner, bai0_reason, error,
                          title="", kind=""):
    """team add 点名 bai0 类别门：校验 --bai0-reason 并返回归一
    类别（无类别返回空串）；非法抛 error、未落行。收口形态
    行落 bai0 除 user-direct（用户亲裁转交）外一律拒落，
    类别写得再全也不放行——收口核查默认审查者自收或落
    pool、不回作者/开单人。"""
    reason = (bai0_reason or "").strip()
    if owner == "bai0" and reason != "user-direct" \
            and is_bai0_closure_row(title, kind):
        raise error(
            "add refused: 合入收口/check 行不落 bai0（收口核查"
            "谁都能做、非 bai0 不可不成立，带 --bai0-reason "
            "类别亦不放行）：审查者自收或落 --owner pool，"
            "不回作者/开单人；确属用户亲裁转交带 "
            "--bai0-reason user-direct 并在标题写明出处，"
            "未落行（板行 9386，ops#933 评论 8034543144）")
    cats = "、".join(f"{k}（{v}）" for k, v in BAI0_REASONS.items())
    if reason and owner != "bai0":
        raise error(
            "add refused: --bai0-reason 只许 --owner bai0 的点名行"
            "（类别是点名 bai0 的留痕，非 bai0 行带它只会污染审计），"
            "未落行")
    if owner == "bai0" and me == "bai0" and reason \
            and reason not in BAI0_REASONS:
        raise error(
            "add refused: --bai0-reason 类别非法"
            f"（合法类别：{cats}），未落行。bai0 自派不带类别"
            "放行，带类别须在合法值域内，非法类别存 meta 会污染"
            "审计留痕（by940528-sudo/muse-ops#878、#961 板行 9308）")
    if owner == "bai0" and me != "bai0" \
            and reason not in BAI0_REASONS:
        raise error(
            "add refused: 点名 bai0 须写明非 bai0 不可类别"
            f"（--bai0-reason <类别>，合法类别：{cats}），"
            "未落行。写不出类别即非 bai0 不可不成立：判断类改"
            "落 pool decide（--owner pool --kind decide "
            "--parties <当事人>）由非当事人裁，能自办的自办，"
            "合入收口/check 默认审查者自收或落 pool、不回作者/"
            "开单人，余项是外部等待的挂既有 expected_wait 行"
            "（--blocked-by <等待行>）不另派平行收口行"
            "（by940528-sudo/muse-ops#878、#961 板行 9308）")
    return reason


def derived_closure_owner(owner):
    """文员派生收口核查行落点判据（出处见 rules.registry）：
    推断出的 owner 为 bai0 时改落 pool，其余原样。推断来源
    （匹配行 owner／PR 作者）与单据正文验收人声明都不是
    非 bai0 不可类别声明：验收人声明只作关闭条件判断归属
    呈现、不作落行路由，核关闭条件谁都能做，默认进池由
    认领者核；认领后确属 bai0 专属类别的，再带类别落行。
    显式点名与专属机制派生（用户点名、否决窗、命令 target、
    本人静默确认、父行后继、作者补机读行等）不经本判据。"""
    return "pool" if owner == "bai0" else owner


def derived_closure_route(owner, missing_mark=""):
    """派生收口行落点＋动作呈现标记：身份缺失标记优先，
    推断 bai0 改落 pool 时明示改落，其余无标记。"""
    routed = derived_closure_owner(owner)
    if missing_mark:
        return routed, missing_mark
    return routed, ("（推断落点 bai0，收口核查不落 bai0、"
                    "改落 pool）" if routed != owner else "")


def escape_close_hint(tid):
    """他人行 done/claim/cancel 拒绝出口指引：事项已被
    证据覆盖时 escape close 双人确认是正解，拒绝文案
    统一指向它、不等 owner/回收。"""
    return ("事项已被证据覆盖/取代/作废时正解 team escape "
            f"{tid} --mode close --reason <证据链接> 提议、"
            "另一成员 --confirm 生效，不等 owner/回收"
            "（板行 9386 missing_exit）")


def other_wait_registration(row, me, wait_only):
    """他人行预期等待补登记判据（出处见 rules.registry）：
    仅带 wait 双件、行 ready、尚无双件、且非本人行时许
    纯新增登记；已有双件的改/清与交接三列仍只许行主。"""
    if not wait_only or (row or {}).get("owner") == me:
        return False
    if row.get("state") != "ready":
        return False
    meta = teamlib.parse_meta(row.get("meta") or "")
    return not meta.get("expected_wait_until") and \
        not meta.get("expected_wait_evidence")


def same_ref_wait_disposal_rows(rows, wait_row):
    """预期等待承接行落下/登记时，同 ref 存量未挂钩行清单
    （出处见 rules.registry）：wait_row 双件齐全时，同 ref
    其它实质 ready 行若既无 blocked_by、又无 expected_wait
    双件，等待关系只在承接行上机读表达、本行仍以裸 ready
    存在，stale_unblocked 只认行自身双件、照常误报久未动
    （出处见 rules.registry）。本判据只派生处置清单、
    不抑制 stale_unblocked：同 ref 兄弟等待不证明本行
    不可办（可独立办的转达/再部署行靠兄弟等待抑制会
    掩盖真静默），处置与否由落行者在回执当场
    逐行三选一。已 gate（blocked_by 非空，含 supersedes
    rewired 改挂承接行）、已有双件、终结/doing、异 ref、
    巡查/文员机制行（自有行级生命周期，非实质处置对象，
    同 cross_ref_wait_rows 口径）不入清单、不重复提示。"""
    wait_row = wait_row or {}
    ref = teamlib.normalize_ref(wait_row.get("ref") or "")
    if not ref or not expected_wait(wait_row):
        return []
    out = []
    for r in rows or ():
        if r.get("id") == wait_row.get("id") or r.get("virtual"):
            continue
        if r.get("state") != "ready" or r.get("blocked_by"):
            continue
        if teamlib.normalize_ref(r.get("ref") or "") != ref:
            continue
        if teamlib.is_patrol_row(r) or is_clerk_check_row(r):
            continue
        if expected_wait(r):
            continue
        out.append(r)
    return sorted(out, key=lambda r: r.get("id") or 0)


def same_ref_wait_disposal_warnings(rows, wait_row):
    """同 ref 存量未挂钩行逐行处置回执文案（判据
    same_ref_wait_disposal_rows 单点）：每行一行，写明
    gate 挂承接行/登记 wait 双件/判 superseded 销行三选一，
    未处置不得静默；现在可独立办的行明示不挂钩照常办，
    不靠兄弟等待掩盖（出处见 rules.registry）。"""
    warns = []
    for r in same_ref_wait_disposal_rows(rows, wait_row):
        warns.append(
            f"same-ref-wait-disposal: 板行 #{r['id']}"
            f"（owner {r.get('owner') or ''}，"
            f"ref {teamlib.normalize_ref(r.get('ref') or '')}）"
            "无 blocked_by/expected_wait 双件，与本预期等待行 "
            f"#{wait_row.get('id')} 同 ref 未挂钩——落行者须"
            "逐行三选一处置、未处置不得静默："
            f"① team gate {r['id']} --blocked-by "
            f"{wait_row.get('id')} --reason <出处>；"
            f"② team note {r['id']} --wait-until <epoch> "
            "--wait-evidence <证据链接> 登记双件；"
            "③ 判 superseded 销行（承接行 add --supersedes "
            f"{r['id']} 或 cancel 并留痕）。"
            "若该行现在可独立办，明示不挂钩理由并照常办理，"
            "勿靠兄弟行等待掩盖其静默")
    return warns


def add_row_warnings(rows, row, title, blocked_by, kind,
                     archived_ids, error):
    """落行前终态校验与警告组合（出处见 rules.registry）：
    标题门控一致性硬拒——校验 supersedes 换行后的
    blocked_by/meta 终态，标题声明前置行号未挂 blocked_by、
    触发型标题无机读门控当场拒明示缺行（判据单点
    teamlib.title_gate_errors，gate/巡查同调）；硬依赖
    （blocked_by 挂工作行而已有对应审查行/含硬依赖语义
    时提示改挂审查行）与二审标记（kind=review 标题含第二审
    语义但首标记未被识别时提示，防再造 derive 不认的二审行）
    只警告不拦截落行（判据单点 teamlib.hard_dep_warnings/
    second_review_mark_warning）。返回警告列表，硬拒抛
    error 未落行。本模块只组合不复刻判据。"""
    errs = teamlib.title_gate_errors(
        rows, row["title"], row["blocked_by"], kind=kind,
        meta=row["meta"], archived_ids=archived_ids)
    if errs:
        raise error("add refused: " + "；".join(errs) + "，未落行")
    warns = teamlib.hard_dep_warnings(rows, title, blocked_by)
    sr = teamlib.second_review_mark_warning(
        kind, teamlib.clean_field(title))
    if sr:
        warns = warns + [sr]
    # 预期等待承接行落下（row 双件齐全）同批派生同 ref
    # 存量未挂钩行处置清单，supersedes 已终结/rewired
    # 改挂的存量行不在清单内（判据同上单点）。
    return warns + same_ref_wait_disposal_warnings(rows, row)


def offline_diff(old_rows, new_rows, me, archived_ids=()):
    """两份板快照间与我有关的变化（纯函数，出处见
    rules.registry）。返回 new/in/out/done/unblocked 五类：
    新落我名下／转给我的／被改派走的／期间办结的／刚解锁的
    （本来就在我名下、旧快照真被卡、新快照已不被卡，含前置
    终结清板未到；真被卡判读走 gate_waiting 单点）。刚解锁
    只在转换轮命中，存量已解行不逐轮重复报。"""
    old = {r["id"]: r for r in old_rows}
    new_by_id = {r["id"]: r for r in new_rows}
    out = {k: [] for k in ("new", "in", "out", "done", "unblocked")}
    for r in new_rows:
        o = old.get(r["id"])
        if (o is not None and o["owner"] == me and o["state"] != "done"
                and r["state"] == "done"):
            out["done"].append(r)
            continue
        if r["owner"] == me and r["state"] != "done":
            if o is None:
                out["new"].append(r)
            elif o["owner"] != me:
                out["in"].append(r)
            elif (o["state"] != "done" and gate_waiting(o, old)
                    and not gate_waiting(r, new_by_id, archived_ids)):
                out["unblocked"].append(r)
        elif o is not None and o["owner"] == me and r["owner"] != me:
            out["out"].append(r)
    return out


FIX_INFLIGHT_SUPPRESS_SEC = 4 * 3600


def fix_inflight_suppression(rows, archive_rows, key, finding, now):
    """归因修复在办抑制判据（出处见 rules.registry）：同键
    已有 done 归因行（patrol src、meta 键或人工标题标记＋
    目标认读）、done 在抑制窗内、且本次命中与上次同静默
    段（段信息双边齐备才比对，缺失以窗为准）时返回上次
    归因行 id，patrol 不重复派生归因行；窗外返回 None，
    同段再命中照常按复发落行。归因行 done 只证明归因与
    修工具已派生，修复合入与存量登记完成在其后，窗内
    重派生只会繁殖同义归因行争认领容量。"""
    seg = str((finding or {}).get("entity_updated_at")
              or (finding or {}).get("since") or "")
    best = None
    for r in list(rows or ()) + list(archive_rows or ()):
        if r.get("state") != "done":
            continue
        src, title = r.get("src") or "", r.get("title") or ""
        if not (src.startswith((teamlib.STALE_ENTITY_SRC_PREFIX,
                                teamlib.STALE_ROW_SRC_PREFIX))
                or title.startswith(("[行级久未动归因]",
                                     "[久未更新归因]"))):
            continue
        meta = teamlib.parse_meta(r.get("meta") or "")
        # 标题认读须带数字边界：子串兜底会把超串异行
        # 误认同键，静默误抑制真静默行。
        if str(key).isdigit():
            title_hit = re.search(
                r"板行\s*#?" + str(key) + r"(?!\d)", title)
        else:
            title_hit = re.search(
                re.escape(str(key)) + r"(?!\d)", title)
        if key not in (meta.get("stale_row_id"),
                       meta.get("stale_ref")) \
                and not src.endswith(":" + str(key)) \
                and not title_hit:
            continue
        prev_seg = str(meta.get("entity_updated_at")
                       or meta.get("since") or "")
        if seg and prev_seg and seg != prev_seg:
            continue
        if 0 <= now - int(r.get("updated") or 0) \
                < FIX_INFLIGHT_SUPPRESS_SEC:
            if best is None or r["id"] > best:
                best = r["id"]
    return best
