#!/usr/bin/env python3
"""boardactivity — 实质板面活动判据单点（判据层，ops#650 板行 4698）。

stale_entity 静默起算与解除阻塞落痕同住一处：判据
substantive_activity_at 只认机读落痕时刻（unblocked_at 与 doing
行的 claimed_at/dispatched/progress_at），落痕侧 stamp_unblocked/
gate_unblocked 写 unblocked_at，两侧口径不许分家。原住 teamlib，
因 teamlib 灰名单只许缩（mech-gates）移出成小模块；teamlib 的
行解析/终结判据仍为单点，本模块只组合不复刻。
"""
import teamlib


def _meta_epoch(meta, key):
    v = str((meta or {}).get(key) or "").strip()
    return int(v) if v.isdigit() else 0


def substantive_activity_at(row, by_id=None, archived_ids=()):
    """活行最近一次实质板面活动时刻（epoch），无可靠记录返回 0。

    stale_entity 静默起算基准（by940528-sudo/muse-ops#650 板行
    4698）：长阻塞单的静默是预期等待，解除阻塞/认领/派工/进度
    之后单据 updated_at 仍停在阻塞前，只看单据时刻会在刚解除、
    刚认领时误报久未更新。只认机器落痕的实质活动时刻——
    meta unblocked_at（reap 自动解除/gate 撤空门控时落）、doing
    行的 claimed_at/dispatched/progress_at；明确不认行 updated、
    lease_until 与 note 类刷新（任意触碰都能刷，认了会掩盖真
    静默）。ready 行不认 claimed_at/dispatched/progress_at：
    那是上一手残留，现行未认领状态下不构成活动。blocked_by
    尚在但前置已全终结（reap 未及清板）时，解除时刻取最晚
    前置终结行的 updated 近似；前置被取代（链式解除）或已
    归档时时刻不可靠，不取、等 reap 落 unblocked_at。"""
    row = row or {}
    meta = teamlib.parse_meta(row.get("meta") or "")
    cands = [_meta_epoch(meta, "unblocked_at")]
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

def stamp_unblocked(row, t):
    """reap 自动解除阻塞时落 meta unblocked_at（done 行不落）。

    stale_entity 静默起算认此机读时刻，不认 updated（note/lease
    刷新同刷 updated，认了会掩盖真静默）。"""
    if row["state"] != "done":
        meta = teamlib.parse_meta(row.get("meta") or "")
        meta["unblocked_at"] = str(t)
        row["meta"] = teamlib.fmt_meta(meta)


def gate_unblocked(meta, was_blocked, blocked, t):
    """gate 撤空门控即解除、落 unblocked_at（同 reap 自动解除）；
    gate 后仍有门控则清旧值，防旧解除时刻在下一段阻塞里冒充活动。"""
    if was_blocked and not blocked:
        meta["unblocked_at"] = str(t)
    elif blocked:
        meta.pop("unblocked_at", None)


def stale_baseline(updated, rows, by_id, archived_ids, now):
    """返回 (board_activity_at, 静默基准)：基准=max(单据
    updated_at, 实质活行最近实质板面活动)。长阻塞刚解除并已
    认领派工时单据时刻旧不是静默；解除后久未认领、doing 认领
    后久无进度/单据更新则基准照样超阈值照报。未来时刻是坏
    数据，不作基准（不换无限宽限）。"""
    activity = max((substantive_activity_at(r, by_id, archived_ids)
                    for r in rows), default=0)
    if activity > now:
        activity = 0
    return activity, max(updated, activity)
