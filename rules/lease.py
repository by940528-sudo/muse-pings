#!/usr/bin/env python3
"""租约判读单函数（工具重构二轮终稿第 16 条；出处见
rules.registry）。

租约回收原三处执行入口——成员机 team.reap、文员租约过期判读、
derive stale-lease 呈现——并成一处：判读只住本文件
lease_verdict，执行只住 reconciler.hygiene.reconcile_reap
（Actions 扫描），derive 只呈现不执行、判读同调本函数。
成员机不再跑回收。

回收判据沿用既有单点口径：
有效租约 = max(lease_until, 分支头时刻 + 1 小时)；租约过期且
分支无新推送双条件齐才 stale。行声明分支但分支事实取不到记
unknown 不误判（沉默不可判定）；/hold 与派单标记保护期内不判
stale（保护提前失效例外：租约过期且活动静默超 T1，判据
boardactivity.dispatch_protection_lapsed）；bai0 ready 点名行豁免在改派面（reconcile_reap），doing
租约照常判。门控等待（出处见 rules.registry）：blocked_by
未解期间活动钟暂停、不判 stale 不回收；解锁后有效租约
并入解锁时刻 + T1 宽限，满宽限照判。调用方有板面上下
文必须传 by_id/archived_ids。纯函数零 IO。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
import boardactivity  # noqa: E402 门控恢复时刻单点
import teamlib  # noqa: E402 判据层同层单点（meta/hold/派单标记读法）
from rules import policy # noqa: E402 阈值单点
from rules.policy import LEASE_PUSH_RENEW_SEC # noqa: E402 阈值单点



def lease_verdict(row, now, branch_pushed_at=None,
                  branch_fact_known=False, by_id=None,
                  archived_ids=()):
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
    if teamlib.is_held(row):
        out["reason"] = "/hold 暂停，不判 stale"
        return out
    resume = boardactivity.gate_resume_at(row, by_id, archived_ids,
                                    now=now)
    if resume is None:
        out["reason"] = "门控等待（blocked_by 未解），活动钟暂停不判 stale"
        return out
    if resume:
        effective = max(effective, resume + policy.T1_SEC)
        out["effective_until"] = effective
    dts = teamlib.dispatched_ts(row)
    lapsed = boardactivity.dispatch_protection_lapsed(
        row, now, resume, lease_until=effective)
    if dts and now - max(dts, resume) < policy.DISPATCH_PROTECT_SEC \
            and not lapsed:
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
    out["reason"] = ("租约过期且活动静默超 T1，派单保护失效"
                     if lapsed else
                     "租约过期且分支无新推送（双条件）")
    return out


def takeover_claim(row, now, takeover, fmt, by_id=None,
                   archived_ids=()):
    """他人 doing 行接管判读（出处见 rules.registry）。

    返回 (takeover_from, error)：判读 stale 且带 takeover 时
    takeover_from 为原 owner、error 为空；未带 takeover 或
    判读非 stale 时 error 写明理由与到期时刻——派单保护期
    内子 agent 可能长施工，抢写同分支比等 owner 更糟。
    fmt 为 epoch 到人读时刻的格式化函数（调用方注入）。
    认领门（额度/bai0 硬拦）不在本判读内，由调用方同走
    池行认领门，接管不绕门。"""
    verdict = lease_verdict(row, now, by_id=by_id,
                            archived_ids=archived_ids)
    lease_s = (fmt(row["lease_until"])
               if row.get("lease_until") else "无")
    tid = row.get("id")
    if not takeover:
        return "", (
            f"#{tid} state=doing（owner {row['owner']}，"
            f"gen {row['gen']}，租约至 {lease_s} JST），未认领；"
            "租约判读 stale 后可用 "
            f"team claim --takeover {tid} 接管"
            + (f"；当前判读：{verdict['reason']}"
               if verdict["reason"] else ""))
    if not verdict["stale"]:
        dts = teamlib.dispatched_ts(row)
        until = ""
        if dts and now - dts < policy.DISPATCH_PROTECT_SEC:
            until = ("，派单保护至 "
                     + fmt(dts + policy.DISPATCH_PROTECT_SEC)
                     + " JST")
        elif verdict["effective_until"] > now:
            until = ("，有效租约至 "
                     + fmt(verdict["effective_until"]) + " JST")
        return "", (
            f"#{tid} 接管被拒：owner {row['owner']} doing，"
            f"租约至 {lease_s} JST，判读非 stale"
            f"（{verdict['reason'] or '租约未过期'}）{until}；"
            "保护期内催 owner progress/落指名行，"
            "判读 stale 后再 --takeover 或等回收送池")
    return row["owner"], ""


def claim_transition(row, me, now, lease_until, holder, was_pool,
                     takeover_from, contract_decider, gate_msg):
    """认领落行转换（出处见 rules.registry）：owner/state/
    租约/gen fencing/holder 与 meta 清理单点，池行新认领与
    接管换手同走；返回更新后的 gate_msg。调用方须先过认领
    门，本函数只做转换不判资格。"""
    row["owner"] = me
    row["state"] = "doing"
    row["lease_until"] = lease_until
    row["gen"] += 1
    row["updated"] = now
    row["holder"] = holder
    if row["blocked_by"]:  # 已全解：同动作清板落 unblocked_at
        row["blocked_by"], _ = [], boardactivity.stamp_unblocked(
            row, now)
    meta = teamlib.parse_meta(row.get("meta") or "")
    dirty = "dispatched" in meta
    if contract_decider and not meta.get("decider"):
        meta["decider"] = contract_decider  # 物化标识自愈
        meta["no_default"] = "1"
        dirty = True
    if was_pool or takeover_from:
        # 池行新认领/接管换手：上一手进度指针属其本机，清掉
        # （出处见 rules.registry）；本人 ready 行指针保留。
        dirty = any(k in meta for k in
                    teamlib.PROGRESS_META_KEYS) or dirty
        teamlib.clear_progress_meta(meta)
    if takeover_from:
        meta["takeover_from"] = takeover_from
        dirty = True
        gate_msg = (f"接管：#{row['id']} 由 {takeover_from} 换手"
                    f"（租约判读 stale，gen {row['gen']}）"
                    + (f"；{gate_msg}" if gate_msg else ""))
    if meta.get("obligation") and (was_pool or takeover_from
                                   or not meta.get("claimed_at")):
        # 同头去重排序键落痕（出处见 rules.registry）：带义务
        # id 的行新认领记 claimed_at（池行覆盖上一手残留），
        # 落盘后复读按先落痕者得判正审。
        meta["claimed_at"] = str(now)
        dirty = True
    if dirty:  # 新认领起算，清上一手的残留派单标记
        meta.pop("dispatched", None)
    for key in ("hold", "hold_by", "hold_at", "hold_ref"):
        dirty = meta.pop(key, None) is not None or dirty
    if dirty:  # claim＝恢复，清派单标记与 /hold
        row["meta"] = teamlib.fmt_meta(meta)
    return gate_msg
