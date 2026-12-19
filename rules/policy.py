#!/usr/bin/env python3
"""rules.policy — 全部判据阈值单点（工具重构二轮终稿第 7 条，
ops#661）。

阈值只在此定义：改阈值只改本文件，判据函数（teamlib/derive/
rules 各类别）与呈现（render）一律引用本模块常量，不另写死
数字、不在各模块留别名定义。纯常量、无依赖（判据层 2）。
"""

# 成员存活/回收阈值：非 bai0 恒 15 分钟一轮，戳龄超 1 小时判
# 静默（漏两轮仍在窗内）；bai0 恒 45 分钟放宽 2 小时，见
# teamlib.stamp_ttl_sec（板行 3384 裁定）。
T1_SEC = 60 * 60

# 定时扫描周期；/ask 两轮无应答 = 已问行龄 >= 2 个周期。
SCAN_CYCLE_SEC = 30 * 60

# 配额周期（天）。
QUOTA_PERIOD_DAYS = 7

# 静默检出阈值单一正本（ops#615 R7 收口，1.5 小时）：行级
# stale_unblocked、单/PR 级 stale_entity、held_only_issue、
# hold 豁免上限、巡查再触发冷却全部引用本值；显示文案走
# teamlib.stale_threshold_label，不另写死小时数。
STALE_THRESHOLD_SEC = 90 * 60
# 无前置阻塞行静默上限与单/PR 级久未更新上限：同值不同对象，
# 分开命名防改一处误伤另一处，值同引单一正本。
STALE_UNBLOCKED_SEC = STALE_THRESHOLD_SEC
STALE_ENTITY_SEC = STALE_THRESHOLD_SEC

# 派单标记保护期：子 agent 长施工靠标记保行不被租约回收。
DISPATCH_PROTECT_SEC = 6 * 3600

# 进度停滞阈值（ops#594）：两个轮次（30 分钟）无进度即报停滞。
PROGRESS_STALL_SEC = 30 * 60

# 二级限流信号新鲜窗：超龄信号不再作二级限流证据。
RATE_SIGNAL_FRESH_SEC = 600

# 「你在卡别人」超 1 小时标（ops#261 Phase 0，与 T1 同值）。
BLOCKING_WARN_SEC = 3600

# 转达攒页送达超时：认领后 2 小时未送达自动回 pool。
RELAY_TIMEOUT_SEC = 2 * 3600

# 租约分支推送续期窗（rules.lease）。
LEASE_PUSH_RENEW_SEC = 3600

# 暂存文件时限：文件名时间戳 +48 小时过期（rules.predicates）。
TRANSFER_TTL_SEC = 48 * 3600

# 斜杠命令轮询扫描回看窗（rules.predicates）。
SLASH_SCAN_WINDOW_SEC = 3 * 3600

# origin 检查宽限（rules.scans）。
ORIGIN_CHECK_GRACE_SEC = 30 * 60

# stuck 判读阈值（teamgraph）：ready 无人认领 4h、派单悬置上限
# 6h、blocker 静默卡人 1h、巡查冷却同静默阈值。
READY_UNCLAIMED_SEC = 4 * 3600
DISPATCH_CAP_SEC = 6 * 3600
BLOCKER_IDLE_SEC = 3600
PATROL_COOLDOWN_SEC = STALE_ENTITY_SEC
