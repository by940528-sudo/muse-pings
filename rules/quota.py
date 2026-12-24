#!/usr/bin/env python3
"""rules.quota — 周用量额度字段归一与硬耗尽判据单点。

纯判读层：teamlib.quota_numbers（呈现四数）与
teamgraph._stale_unblocked（stale 派生抑制）共用本模块的
字段归一，quota_exhausted 为耗尽判据唯一实现。独立小模块
承接判据，teamlib 灰名单体量只许缩（同 checksready 先例）。
出处见 rules.registry。
"""
import calendar
import time

from rules.policy import QUOTA_EXHAUSTED_PCT  # noqa: E402 阈值单点


def quota_int(v):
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


def quota_reset_epoch(meta):
    """reset_at 归一为 epoch：JST 字符串（戳 raw 形状）或
    epoch 整数（解析后形状）；缺值/坏值 -> None。"""
    raw = (meta or {}).get("reset_at")
    if isinstance(raw, str) and not raw.strip().lstrip("-").isdigit():
        try:
            return calendar.timegm(
                time.strptime(raw, "%Y-%m-%d %H:%M JST")) - 9 * 3600
        except (ValueError, OverflowError):
            return None
    return quota_int(raw)


def quota_exhausted(meta, now):
    """owner 周用量硬耗尽判据单点（出处见 rules.registry）：
    戳 used_pct 达 QUOTA_EXHAUSTED_PCT 且 reset_at 在未来
    才算耗尽；缺值/坏值/已重置返回 False（照常检出，
    不猜额度、不把未知当耗尽掩盖静默）。meta 形状同
    quota_numbers（戳 raw 字符串或解析后 int）。"""
    used = quota_int((meta or {}).get("used_pct"))
    if used is None or used < QUOTA_EXHAUSTED_PCT:
        return False
    end = quota_reset_epoch(meta)
    return end is not None and end > now
