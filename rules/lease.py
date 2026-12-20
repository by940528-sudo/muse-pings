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
stale；bai0 ready 点名行豁免在改派面（reconcile_reap），doing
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
    if boardactivity.expected_wait_active(row, now):
        out["reason"] = "预期等待未到期（双件登记），不判 stale"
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
    if dts and now - max(dts, resume) < policy.DISPATCH_PROTECT_SEC:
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
