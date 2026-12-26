#!/usr/bin/env python3
"""teamlib — 判据层共享库（ops#610 R2 分层后定位）。

事实解析与形状（板行/meta/戳/ref/仓注册表/成员身份/新鲜度形状）
的唯一正本在 schema.py（事实层）；本模块只装判据：义务/评审/租约/配额/关单/巡查等判读单点，判据内部复用 facts 形状。下层不依赖
上层：facts 不 import 本模块，事实层模块不再为解析上行依赖判据层。

下方 from schema import 是判据层内部复用＋存量上层调用点
（team/derive/clerk/呈现层 teamlib.<事实符号>）的过渡面：定义只在
facts 一处；上层调用点按 R3/R5/R6 各段迁移到 schema.<符号>，
R7 以 grep 清零验收，本件不跨段改在飞 PR 同段文件。
"""
import calendar
import json
import os
import re
import time
from datetime import datetime, timezone, timedelta
from urllib.parse import quote, unquote

import schema  # noqa: F401  事实层正本（判据层向下依赖）
from schema import (  # noqa: F401
    ACCOUNT_LOGIN, BOARD_HDR, HEAD_DECL_LINES, JST, MEMBERS, MEMBER_SHAPE,
    ORG_REPO_REGISTRY, REPO_AUTH, REPO_BASE, REPO_FULL, REPO_LANG, REPO_NAMES, REPO_OWNER, REPO_REGISTRY, REPO_SHORT, ROW_KINDS,
    ARCHIVE_BRANCH, ARCHIVE_DIR, VALID_OWNERS, WORLD_FRESH_SEC, agent_line,
    author_identity, author_prefix, checked_owner, clean_field,
    derive_members, dump_row, fetch_args, fetch_refspec, fmt_meta,
    freshness, head_decl_lines, identity_candidates, identity_clues,
    identity_rows, load_board_dir, load_stamps_dir, make_ref,
    member_chinese_name, member_sort_key,
    next_row_id, normalize_ref, parse_board, parse_board_checked,
    parse_head_single_declaration, parse_meta, parse_ref, parse_stamp,
    is_org_repo, merge_commit_text, org_block_for_brief, org_block_for_row, org_repo_lang, org_rule_block_lines, lang_write_check, lang_block_message, ref_targets_org_repo, row_targets_org_repo, obligation_targets_org_repo, text_targets_org_repo, refspec_covers, repo_auth, repo_full_name, repo_full_target, repo_lang, repo_owner, repo_ref_alt, resolve_board_candidates, resolve_identity,
    row_line, same_snapshot, snapshot_id, valid_owner,
    format_gm_segments, gm_stamp_lines, parse_gm_segments,
)
from archiveio import archive_row, archived_ids_branch, load_archive_rows  # noqa: E402,F401
from schema import _epoch_or_none  # noqa: E402,F401 新鲜度形状内部件
from rules.checksready import checks_fallback_part  # noqa: E402 替代核实分部（出处见 rules.registry）
from rules.quota import (  # noqa: E402,F401 额度判据单点（出处见 rules.registry）
    quota_exhausted, quota_int as _quota_int,
    quota_reset_epoch as _quota_reset_epoch)
from rules.policy import (  # noqa: E402,F401 阈值单点
    BLOCKING_WARN_SEC, DISPATCH_PROTECT_SEC, PROGRESS_STALL_SEC,
    QUOTA_PERIOD_DAYS, RATE_SIGNAL_FRESH_SEC, RELAY_TIMEOUT_SEC,
    SCAN_CYCLE_SEC, STALE_ENTITY_SEC, STALE_THRESHOLD_SEC,
    STALE_UNBLOCKED_SEC, T1_SEC)

# QUERY_SCHEMA_VER 沿革（23 及以前）：23＝stuck disclosures 增 xrepo_errors（仓名->截断脱敏错误原文）与 gh_unknown_detail（ref->失败原因），patrol 收件箱同步呈现，unknown 不再只有仓名/计数；local:ages 改最新往回走组合变化即停（结果等价、只提速）。22＝R7 收口：静默检出阈值 2 小时改 1.5 小时（STALE_THRESHOLD_SEC 单一正本，派生点同调、显示走 stale_threshold_label）；巡查落行并入文员 15 分钟轮、patrol.yml 撤。21＝新增只读查询 team ready（PR 就绪一句话判据，teamlib.pr_ready_verdict 唯一判据＋derive.verdict_chain 复用，render.ready_result/fmt_ready 同 dict 双呈现）；team quota 顶部配额一句话（teamlib.rate_limit_verdict 区分 core/二级限流）＋周用量与 core 余量分行标注。20＝stuck 新增 progress_stalled 类（doing＋派单标记＋进度指针行，基准 max(dispatched, progress_at) 超 PROGRESS_STALL_SEC 30 分钟报进度停滞回明最后进度时刻/阶段/计数，patrol 按行落 pool 检查行 src=patrol-progress-stalled:<行号>）；row_view 增 progress 指针/时刻/阶段/计数。19＝静默检出阈值统一 3 小时改 2 小时（用户 2026-12-18 亲令），teamlib.STALE_THRESHOLD_SEC 单一正本，stale_unblocked/stale_entity/held_only/hold 豁免上限/巡查冷却同调；18＝stuck 新增 held_only_issue 类（open 单名下实质行已有终结、剩余活行全为 /hold 暂停且 hold 超 3 小时，patrol 按单落 pool 检查行 src=patrol-held-only:<ref>，处置＝证据齐关单/复测独立成行或事故重开/事件依赖 gate，不许关单挂未来时间窗）；stale_entity 的 hold 豁免加 3 小时上限（hold_at 超窗不再抑制，防无到期 hold 无限掩盖静默）；17＝stuck 撤 zombie_issue 类（板行全终结单未关改文员直关，巡查不报不落行），stale_entity 让位简化；16＝closed_issue_open_rows 整类豁免文员静默行（kind=silence/src=clerk-silence*，teamlib.is_silence_row 单点；静默行 ref 借挂 SILENCE_REF 已关单或借挂活行单随后关闭，均不再触发巡查关单收尾行循环再生，stuck 逐 ref 查询面同口径排除静默行）；15＝zombie_issue finding 增 entity_title、patrol 按单落 pool 收尾行 src=patrol-zombie-issue:<ref>（不再只进聚合巡查行），档案豁免改标题形态判读（teamlib.is_archive_title，子串「档案」误豁免 整类修复）；14＝方案 C：stuck findings 新增 title_gate_mismatch 类（存量未 done 行标题门控声明与 blocked_by/hold 机读门控不一致，判据单点 teamlib.title_gate_errors 与 add/gate 同调）（原 12 号与 main 撞号顺延 13，两次与 main 撞号，顺延 14）；13＝stuck 时延预算与进度降级（方案 B）：跨仓取数收窄 open 列表轻快照、总预算缺省 55s、单请求超时 min(15s,剩余预算)，disclosures 新增 unknown_segments/budget_sec/elapsed_sec/xrepo_degraded，预算耗尽段 unknown 披露不当干净，本地板面段先行输出，逐 ref 查询面走 stuck_gh_query_refs 全 kind、本地 ages 预算降级与 ref 在途超时同列 unknown_segments（原 12 号与 main 撞号，顺延 13）；12＝stuck findings 新增 closed_issue_open_rows（反向僵尸：issue 已 closed 名下仍有 ready/doing 实质行，patrol 按单落 pool 收尾行 src=patrol-closed-issue:<ref>）；行级 stale_unblocked 接自动落行（patrol 按行落 pool 检查行 src=patrol-stale-row:<行号>，与 stale_entity 同机制，不再只进聚合巡查行）；11＝广播行 24h 预期等待窗删除，pool ready 广播行落行后下一轮即报 ready_unclaimed（不设等待窗）、预期等待段 恒空（字段保留兼容）、broadcast_deadline 字段撤；10＝等待期功能删除（not_before 字段/long_pure_wait/未到期隐藏全删，存量 meta 残留不再判读，预期等待段 只剩广播行项）；9＝stuck findings 新增 stale_entity（非阻塞单/PR 最后更新超 3 小时，单/PR 级含无行单，patrol 按对象落 pool 检查行、src=patrol-stale-entity:<ref> 机读计数；查询面 --json 口径版本，render 输出 schema 字段，口径变更才递增、随 team_ver 一同分发）；8＝stuck 撤 pr_no_review_row/pr_changes_no_rework/pr_head_no_review 三类与 pr_facts_unknown 披露（derive review/rework/re-review 义务替代呈现）；7＝stuck findings 新增 zombie_issue（板行全 done 超 3 小时 issue 仍 open，巡检读单范围补僵尸单），旧 done 行 board_gh_conflict 逐行判据整类取代、disclosures 撤 gh_done_window_days；6＝用户 2026-12-13 23:41/23:45 亲令：stuck findings 新增 long_pure_wait（not_before 剩余超 3 小时且无用户批准出处）与 stale_unblocked（ready 无未满足前置、updated 超 3 小时未动）两类，预期等待段 只收 3 小时内或带批准出处的 not_before 并增 not_before_approved 字段；5＝广播行（[全队]/[通知] 前缀或 meta broadcast=1）pool ready 归 预期等待段 单列（entry 增 kind/broadcast_deadline 字段）、超 24h 未关再报 ready_unclaimed；4＝stuck 预期等待单列（预期等待段 字段只增、不计卡住数）＋dangling_block 跳过 done 行；3＝Phase 0 stuck 新增 blocker_idle 类别＋row_view 增 branch/next/wo（字段只增）；2＝stuck 两型判据（findings 类别只增）
QUERY_SCHEMA_VER = 57    # 57＝归因行标题标记收敛（[巡扫处置]题内含归因、[久未更新归因]与既有标记同认，判据 boardactivity.is_attribution_row 单点，fix_inflight 同源）＋capability 多 slug 全持语义（meta capability 逗号清单、任一分量坏整值作废、分组键规范串、持有者须全含才算可派，判据 boardactivity.parse_capability_value/capability_holders 单点），字段不变、判据口径变；56 及以前沿革见下行与 render.py 文件头。
# 56＝stale_entity/stale_unblocked 实质活动候选增 meta returned_at/ready_at（租约回收送回 ready、/ready 恢复即新静默段起点，判据 boardactivity.substantive_activity_at 单点，落痕 reconciler.hygiene 两回收落痕；出处见 rules.registry），字段不变、判据口径变（原 54 与 main 撞号、main 已至 55，同步 main 解冲突顺延 56）。55＝title_gate 认持有者前提声明（missing_dependency，板行 10632）：标题「前提/需…持有者」「等…持有者认领」须带 capability meta 或 blocked_by/hold 机读表达，裸 ready 落行即拒、存量巡查 title_gate_mismatch 同判据（判据 title_gate_errors 单点，出处见 rules.registry）；capability_suspected 词表补持有者认领/登录持有者呈现分列，字段不变、判据口径变。54＝capability_pending/relay_pending 单列（muse-pings#497，render 沿革已记、teamlib 值漏递增本批补齐）。53＝stale_entity 认 capability confirmed 阻塞（pool ready＋meta capability 合法 slug 时单级不叠归因行，判据 boardactivity.capability_gate_pending 单点、slug 判读与 poolqueue 分列同源，出处见 rules.registry），行级 stale_unblocked 不变、混合/suspected/具名/坏 slug 照报，字段不变、判据口径变。52＝stale_unblocked/stale_entity 认静默链覆盖（指名 owner 有活静默问行/升级行时双面抑制、问行超 STALE_THRESHOLD_SEC 未升级链断裂照报、静默行本身不自触发，判据 boardactivity.silence_chain_covered 单点，出处见 rules.registry），字段不变、判据口径变。51＝stale 派生消费 bai0_reason 用户面标记（relay/user-action/human-confirm 窗内双面抑制、超 24h relay 窗照报，判据 boardactivity.bai0_user_facing_pending 单点，出处见 rules.registry），字段不变、判据口径变。50＝stale_entity 认行级活动覆盖（progress_stalled/dispatch_stale 活 finding 或 progress 检查行活行/冷却内人工 done 且基准未变，判据 boardactivity.activity_covered_rows 单点，出处见 rules.registry），字段不变、判据口径变。49＝pool 容量信号分列归因存量/能力门（confirmed 机读 meta capability＋suspected 标题启发只呈现）/真可认领余量三类互斥求和、assignable 与 over 排除 bai0（判据 poolqueue.pool_queue_capacity 单点，constrained 分子仍总深度暂不改），stuck disclosures 增 merged_review_escape_candidates（kind=review/re-review pool ready 行 ref PR 已 merged 候选，patrol 派生 escape close 系统提议、第二人 confirm 才生效，出处见 rules.registry），字段只增、判据口径变。48＝stuck 增 pool 队列容量聚合判读（判据 poolqueue.pool_queue_capacity 单点，出处见 rules.registry）：产能受限时 stale_unblocked 原行/行级归因行/blocker 为 ready pool 行的 blocker_idle 下游 finding 标 queue_aggregated 并保留逐项清单，disclosures 增 pool_queue 容量信号（pool ready 深度/可派人数/over 人数/最老排队年龄/聚合项稳定键），patrol 只派生一条聚合义务；真卡死逐项照报，字段只增、判据口径变。47＝blocker_idle 增 blocker_id/blocker_owner/blocker_state/blocker_updated/relay_pending 字段，blocker owner=bai0 静默未超 24h 标 relay_pending 单列不进聚合巡查唤醒、超窗恢复（判据 teamgraph.board_findings 单点，出处见 rules.registry），字段只增、判据口径变。46＝stale_entity 认静默可行动行 owner 额度硬耗尽抑制（判据 rules.quota.quota_exhausted 单点，与行级 stale_unblocked 同口径，出处见 rules.registry），字段不变、判据口径变。45＝title_gate 认等外部事件声明（missing_dependency，出处见 rules.registry）：标题以「等…外部事件/等下一次…场合·核查」起头的等待声明不分 kind 须带 blocked_by 或 --hold 机读门控，裸 ready 落行即拒（判据 title_gate_errors 单点，出处见 rules.registry），字段不变、判据口径变。44＝ready/merge 就绪判据增 checks 403 替代核实（出处见 rules.registry）：check-runs HTTP 403 时以 Actions runs（head_sha）＋mergeable_state=clean/has_hooks 明示替代，verdict 增 checks_fallback 字段，红/未完成照拦、替代读不到或 mergeable 非 clean 照 unknown 不假绿，判据 pr_ready_verdict 单点；字段只增、判据口径变（原 43 与 main 撞号、main 已至 43 等待功能删除，同步 main 解冲突顺延 44）。43＝等待功能删除（出处见 rules.registry）：预期等待双件/到期分类/等待单列段/row_view 等待呈现全删，存量 meta 残留不再判读、不抑制任何检出，等待不合法、受阻只认 blocked_by 指具体承接行。42＝stale_entity 认跨 ref 预期等待承接行（boardactivity.跨 ref 等待承接 单点，出处见 rules.registry）：他 ref 活行双件齐全且题内明写本单 ref/证据链接指向本单/裸号带关闭处置语境时不报无实质行久未更新，本单自有可行动行静默照报；字段不变、判据口径变（原 40 与 main 撞号、main 已至 41，同步 main 解冲突顺延 42）。41＝ready/merge 就绪判据改相对 base 差分：PR 头红 check 与 base 头同名最新亦红者降存量红明示不拦（verdict 增 stock_red 字段），base 绿/无此 check/读不到照拦、pending 不豁免、unstable 仅全存量红无 pending 时降明示，判据 teamlib.pr_ready_verdict 单点（原 40 与 main 撞号、同步 main 解冲突顺延 41）。40＝stale_entity 认跨 ref 预期等待覆盖（boardactivity.covered_by_预期等待，meta 覆盖 ref），字段不变、判据口径变。39＝row_view 增 预期等待 双件呈现（until/evidence，无双件为 null，判据 boardactivity.预期等待 单点，出处见 rules.registry），字段只增。38＝stuck/find 逐 ref 读改走 mergegate.ref_api 路由（出处见 rules.registry）：组织仓成员机注册凭据现读、无凭据面（Actions patrol）消费成员机发布面 orgfacts，open/closed-merged 可核不再 gh_unknown 且打架类 finding 照报，缺失/过期/真 404 仍 unknown，团队仓零 REST 不变；字段不变、判据口径变。37＝blocker_idle 认 预期等待 双件抑制（boardactivity.预期等待_active 单点，出处见 rules.registry）：blocker 行或等待行任一端双件未到期不报 blocker_idle（patrol 消费 stuck findings 同口径，不再逐轮重落巡查行），到期 预期等待_expired decide 承接且 blocker_idle 恢复照报，双件缺一/坏值照报；字段不变、判据口径变。36＝stale_entity 实质行排除文员机制检查行（boardactivity.is_clerk_check_row 单点，出处见 rules.registry）：实质工作行全阻塞时不再因机制检查行可行动而误报非阻塞久未更新；字段不变、判据口径变。35＝文员/patrol/wholeskip/派生落行统一落 meta created_at（teamlib.with_origin_meta 单点，出处见 rules.registry）：stale 静默段对文员新生行自落行时刻起算、未满阈值不报（此前缺戳退回单据 updated 出生即超阈）；字段不变、判据口径变。34＝久未更新归因回路（出处见 rules.registry）：stale_unblocked 自指命中归因行（深度封顶一层）、finding 增 attribution_row 字段、两类 action 改归因＋修工具义务；patrol 归因行不自动收尾只标注消解、同签名已归因在办并入计数、复发引用上次。33＝预期等待 双件判据去 held 前置（出处见 rules.registry）：note 登记双件未 hold 行未到期同样抑制 progress_stalled/owner_silent/dispatch_stale/lease_expired/stale_unblocked/stale_entity 与租约回收/SLA，到期 预期等待_expired 落 pool decide、行级检出恢复常态，双件缺一/坏值照常检出。32＝held_only/stale_entity 认预期等待双件：剩余活行双件齐全不报 held_only、stale 非阻塞判定认双件，未到期预期等待/到期 预期等待_expired decide 承接不双报，双件缺一照常检出；team add --hold 同写 hold_at=创建时刻。31＝预期等待机读呈现（meta 预期等待_until/evidence＋hold，出处见 boardactivity.预期等待）：到期前三类活动检出抑制，到期未终结 stuck 新增 预期等待_expired 类、patrol 落 pool decide 再裁。30＝门控等待活动钟暂停（出处见 rules.registry）：doing 行 blocked_by 未解期间 progress_stalled/dispatch_stale/lease_expired 不检出、租约不回收，解锁后活动钟自解锁时刻恢复（progress 基准/派单上限/租约宽限同取 gate_resume_at）；owner_silent/blocker_idle/dangling/cycle 照报。29＝stale_entity finding 增 stale_row_ids（见 render.py）；28＝（出处见 rules.registry，原 27 与 main 撞号、同步 main 解冲突顺延 28）：stale_entity/stale_unblocked 静默起算的实质板面活动候选增 meta created_at（新建可行动行落行即活动，未满阈值不报、创建后静默满阈值照报）；27＝closed_issue_open_rows/board_gh_conflict finding 增 closed_at_unknown 字段、disclosures 增 closed_at_unknown_refs，closed_at 缺失时照报并披露 unknown、证据锚豁免只认显式标记；26＝（原 24、25 先后撞号，同步 main 解冲突顺延 26）：stale_entity/stale_unblocked 静默起算计入 blocked 期间，逐可行动行 max(对象 updated, 解锁时刻 teamlib.unblocked_since, 实质板面活动) 取最早一段，刚解锁不误报、满阈值照报。25＝stuck board_gh_conflict/closed_issue_open_rows 区分证据锚 follow-up 行（teamlib.is_evidence_anchor_row 单点），证据锚行不报打架/反向僵尸；24＝stale_entity 静默基准计入实质板面活动，finding 增 board_activity_at（沿革见上一行与 render.py）
_DISCLOSURE_TOKEN_RE = re.compile(
    r"github_pat_[A-Za-z0-9_]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|hsurr:[A-Za-z0-9._~+/=-]+|xox[baprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}|sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|AIza[A-Za-z0-9_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?i:bearer)\s+[A-Za-z0-9._~+/=-]{16,}|(?i:authorization)\s*[:=]\s*\S+")


def disclosure_error(text, limit=300):
    """unknown 披露错误原文（ops#666）：折叠空白、令牌形态脱敏、截断；只增披露不改判据，凭据类内容不落披露面。"""
    s = " ".join(_DISCLOSURE_TOKEN_RE.sub("<redacted:token-shape>", str(text or "")).split())
    return s[:limit] + "…（截断）" if len(s) > limit else s

AUTO_ASSIGN_EXCLUDED = frozenset({"bai0"})  # bai0 不自动接活，只走点名行

# 自动行点名推进处置义务（by940528-sudo/muse-ops#509 板行 3524）：工具生成的一切自动板行
# （评论捕手行、巡查 stale/异常行、文员 needs-human 与其余自动落行）在行文模板里自带本段，
# 由生成端机械写入、不靠落行人手写（EXP-0001）。被叫起来的人处置终点不是核销自己这行，
# 而是事项往前走一步：等具体成员先落指名行给该成员（EXP-0004/0006），等外部条件写明等
# 什么与到期动作（EXP-0007）。生成点统一走 with_advance_duty 追加（幂等）；存量行不追溯。
ADVANCE_DUTY_MARK = "【点名推进义务】"
AUTO_ROW_ADVANCE_DUTY = (ADVANCE_DUTY_MARK + "办结本行前先判本事项还在等谁：等具体成员的，先落指名行"
    "给该成员（写清等他做什么）再关本行；等外部条件的，写明等什么、到期动作（gate/blocked_by）；"
    "只核销本行、事项未推进的关行不算处置（by940528-sudo/muse-ops#509）")


def with_advance_duty(title):
    """自动行标题追加点名推进义务段（幂等）。空标题原样返回。"""
    title = (title or "").strip()
    if not title or ADVANCE_DUTY_MARK in title:
        return title
    return f"{title}；{AUTO_ROW_ADVANCE_DUTY}"


# 评审适格与排除判据分工（ops#611 R3 登记，边界以此为准）：
# 涉事排除名单生成唯一正本 derive.review_excluded（作者/推头者/
# 当前头 approver，第二审另含历任 verdict 作者、确认复核原复核
# 者例外）；本模块三件只判呈现/认领面、不生成排除名单——
# presentation_allows 判定向呈现范围与扩呈现时点、
# confirm_review_block 判确认复核身份约束、row_excluded 读板行
# meta 机读排除名单（落行时由 review_excluded 口径写入）。
# 三者与 excluded 名单的组合判读在 derive.claimable_by 与 team
# claim 两面同调，不在各面另拼排除条件。

def effective_presentation(ob, now=None):
    """义务当前呈现态（板行 3156）：快照标 targeted 但 expand_at 已过即 expanded，
    与 presentation_allows 同一时刻判读，供 render 标签等呈现面现算。"""
    if ob.get("presentation") != "targeted":
        return ob.get("presentation")
    expand_at = ob.get("expand_at")
    if now is None or expand_at is None:
        return "targeted"
    try:
        return "expanded" if float(now) >= float(expand_at) \
            else "targeted"
    except (TypeError, ValueError):
        return "targeted"


def presentation_allows(ob, member, now=None):
    """派生义务呈现判据唯一正本（板行 3156）：next 呈现、门铃池
    过滤与 team claim 共用。world 快照可能生成在扩呈现前、仍标
    presentation=targeted——判读必须带当前时刻核 expand_at，
    now>=expand_at 即按 expanded 放行，不等快照刷新；未到
    expand_at 只向 presented_to 名单开放。presented_to 为空＝
    不定向拦截（事实缺失不藏死义务）。excluded/bai0 排除由
    调用方判，本函数只判呈现范围，扩呈现不扩到被排除者。"""
    presented = ob.get("presented_to") or []
    if ob.get("presentation") != "targeted" or not presented:
        return True
    if member in presented:
        return True
    expand_at = ob.get("expand_at")
    if now is None or expand_at is None:
        return False
    try:
        return float(now) >= float(expand_at)
    except (TypeError, ValueError):
        return False


def confirm_review_block(ob, member, now=None):
    """确认复核适格判据唯一正本（板行 3312）：大件复核打回返工后
    首审复审通过、进入原复核者确认复核阶段（derive 义务带
    confirm_reviewer）时，未超时只许原复核者认领，他人硬拒并
    明示原因；到 expand_at（派生义务超时扩呈现时点，与呈现
    同一时刻）后扩到全体适格成员（作者/首审/bai0 排除仍由
    调用方判，本函数只判确认复核身份约束）。derive 呈现、
    claimable_by、team claim（ref 与板行号两路）同调本函数，
    不各写一份。expand_at 或 now 缺失＝无超时证据，按未超时
    判（只放原复核者），不凭事实缺失放行他人。返回拒绝说明
    或 None。"""
    confirm = (ob or {}).get("confirm_reviewer")
    if not confirm or member == confirm:
        return None
    expand_at = ob.get("expand_at")
    if expand_at is not None and now is not None:
        try:
            if float(now) >= float(expand_at):
                return None
        except (TypeError, ValueError):
            pass
    when = ""
    if expand_at is not None:
        try:
            when = ("，扩呈现时点 " + datetime.fromtimestamp(
                float(expand_at), JST).strftime("%m-%d %H:%M") + " JST")
        except (TypeError, ValueError, OverflowError, OSError):
            when = ""
    return (f"确认复核阶段：须原复核者 {confirm} 确认复核"
            f"（复核打回返工后首审复审已通过），未超时{when}，"
            f"{member} 不可认领；等原复核者认领或超时扩呈现后"
            "全体适格成员可认领")

# 派生义务 kind → 呈现/认领路径单一登记表（by940528-sudo/muse-ops#519
# 裁定 A 板行 3627）：derive 全部义务 kind 在此一处登记，team next
# 池呈现/收件箱/挂起段、doorbell claimable_pool 可认领计数与空轮
# 判定、team claim <ref> 可认领面、render 认领提示一律从本表
# 派生，不再各写一份字面名单（两处名单漂移正是 work-issue/
# degraded-issue 有计数无呈现、close/stale-lease 有计数无成员
# 消费者的根因，EXP-0012 展示与计数同源、EXP-0004 无成员消费者
# 不进成员计数）。新增 derive kind 必须先在此登记路径，枚举夹具
# （clerk/tests/obligation_routes_test.py）断言 derive 全部 kind
# 均有登记，未登记即测试失败。
# 字段：rank=next 池呈现序（审查/决断在 work 之前，裁定细则 3）；
# pool_targets=next 池派生呈现的 target.type（空＝不走派生池呈现，
# 板行载体/机器动作另见 board_carrier/machine）；inbox=assignee
# 本人收件箱派生呈现；suspended=挂起段呈现（target 限定同
# pool_targets，unblock 例外按板行目标）；claim_ref_targets=
# team claim <ref> 可认领的 target.type；count_targets=doorbell
# 成员可认领计数口径（含板行载体形态：呈现走板行、计数仍是一项，
# 与 next 池呈现项数对账；close/stale-lease 消费者是文员/IO
# 机器动作，恒空不计数）。
OBLIGATION_ROUTES = {
    "unblock": {"rank": 0, "pool_targets": (), "inbox": True,
                "suspended": True, "board_carrier": True,
                "machine": False, "claim_ref_targets": (),
                "count_targets": ()},
    "conflict": {"rank": 1, "pool_targets": ("pr", "issue"),
                 "inbox": True, "suspended": True,
                 "board_carrier": False, "machine": False,
                 "claim_ref_targets": ("pr", "issue"),
                 "count_targets": ("pr", "issue")},
    "rework": {"rank": 2, "pool_targets": ("pr",), "inbox": True,
               "suspended": True, "board_carrier": False,
               "machine": False, "claim_ref_targets": (),
               "count_targets": ("pr",)},
    "re-review": {"rank": 3, "pool_targets": ("pr",), "inbox": True,
                  "suspended": True, "board_carrier": False,
                  "machine": False, "claim_ref_targets": ("pr",),
                  "count_targets": ("pr",)},
    "review": {"rank": 4, "pool_targets": ("pr",), "inbox": True,
               "suspended": True, "board_carrier": False,
               "machine": False, "claim_ref_targets": ("pr",),
               "count_targets": ("pr",)},
    "decide": {"rank": 5, "pool_targets": ("issue", "board"),
               "inbox": True, "suspended": True,
               "board_carrier": True, "machine": False,
               "claim_ref_targets": ("issue",),
               "count_targets": ("issue", "board")},
    # work 两形态分路（裁定细则 1）：target=issue 无板行载体，
    # 走 next 池派生呈现＋claim <ref> 落租约行；target=board
    # 已有板行呈现，不进派生呈现防双份，计数仍计一项。
    "work": {"rank": 6, "pool_targets": ("issue",), "inbox": False,
             "suspended": True, "board_carrier": True,
             "machine": False, "claim_ref_targets": ("issue",),
             "count_targets": ("issue", "board")},
    # degraded 与 work 同构漏网（裁定细则 4）：issue 形态进池
    # 呈现＋claim <ref> 落 check 行（作者 excluded 硬拦不变）；
    # member 形态（心跳过期）同进池呈现供他人处置，无 ref
    # 不走 claim <ref>，呈现行 command 明示处置动作。
    "degraded": {"rank": 7, "pool_targets": ("issue", "member"),
                 "inbox": False, "suspended": True,
                 "board_carrier": False, "machine": False,
                 "claim_ref_targets": ("issue",),
                 "count_targets": ("issue", "member")},
    "close": {"rank": 99, "pool_targets": (), "inbox": False,
              "suspended": False, "board_carrier": False,
              "machine": True, "claim_ref_targets": (),
              "count_targets": ()},
    "stale-lease": {"rank": 99, "pool_targets": (), "inbox": False,
                    "suspended": False, "board_carrier": True,
                    "machine": True, "claim_ref_targets": (),
                    "count_targets": ()},
}


def _obligation_target_type(ob):
    return ((ob or {}).get("target") or {}).get("type") or ""


def obligation_route(ob):
    """义务的登记路径；未登记 kind 返回 None（呈现/计数/认领
    一律 fail-closed 不放行，靠枚举夹具在上线前拦下）。"""
    return OBLIGATION_ROUTES.get((ob or {}).get("kind"))


def obligation_rank(ob):
    route = obligation_route(ob)
    return route["rank"] if route else 99


def obligation_in_next_pool(ob):
    """next 池派生呈现判据（登记表唯一口径）。"""
    route = obligation_route(ob)
    return bool(route) and _obligation_target_type(ob) in \
        route["pool_targets"]


def obligation_in_inbox(ob):
    """本人收件箱派生呈现判据：work/degraded 无 assignee 不进
    收件箱（裁定细则 1），close/stale-lease 机器动作不进。
    例外：广播逐人份额义务（kind=work、subtype=
    broadcast-share:<本人>、assignee 定向，板行 3831）进
    本人收件箱——板行面只列缺席名单，份额义务须送达本人
    才不靠巡查催办。"""
    if (ob or {}).get("kind") == "work" and str(
            (ob or {}).get("subtype") or "").startswith(
            "broadcast-share:") and (ob or {}).get("assignee"):
        return True
    route = obligation_route(ob)
    return bool(route) and route["inbox"]


def obligation_suspended_presented(ob):
    """挂起段呈现判据：与池呈现同 target 限定（work-board
    挂起走板行面不双份，close/stale-lease 不进成员呈现）。"""
    route = obligation_route(ob)
    if not route or not route["suspended"]:
        return False
    if route["pool_targets"]:
        return _obligation_target_type(ob) in route["pool_targets"]
    return True


def obligation_member_counted(ob):
    """doorbell 成员可认领计数判据（与呈现同登记表派生）：
    close/stale-lease 机器消费者恒不计，空轮判定随之。"""
    route = obligation_route(ob)
    return bool(route) and _obligation_target_type(ob) in \
        route["count_targets"]


def obligation_claim_ref(ob):
    """team claim <ref> 可认领判据（登记表唯一口径）。"""
    route = obligation_route(ob)
    return bool(route) and _obligation_target_type(ob) in \
        route["claim_ref_targets"]

# 审查行判定正本（ops#93：team 与 clerk 原双份且语义分歧，此处唯一定义；
# clerk 侧改引在文员单）。kind 列是状态机正本：kind 非空只认 kind；
# 旧行 kind 为空时回退标题首标记（标题中段出现标记不算，防误判普通行）。
#
# 首标记归一（板行 3117）：存量标题标记写法不止 [复核]/[二审] 一种——
# [复审]（板行 3100 池两审第二审实证，旧标记集不认致 derive 把首审
# approve 误判终审派 merge-ready）、[复核/二审]、[复核/第二审]、
# [二审·重落]、[复审·补落]、裸前缀「复核 by…」都曾真实落板。故判据
# 不再逐字比对整串前缀，只取标题首标记的核心词：首个 [...]／【...】
# 内按 /·・-—:：空白 切出的第一段，或裸前缀核心词（后跟空白/冒号）。
# [复核确认·bai10]／[续办复核合入] 这类合入承接行核心词不是复核，
# 不误认第二审；中段提及（如「[审] …返工后[复审]指回」）核心词是
# 审，仍是一审，不许中段逃逸（板行 2318）。
REVIEW_MARK_CORES = frozenset({
    "审", "审查", "审合", "一审", "首审", "二审", "第二审",
    "复审", "再审", "复核", "终审", "合入"})
# 第二审核心词（板行 2976＋3117）：池两审的复核/二审环节。复审/再审
# 原指打回返工后的再审，但实证中已被用作池两审第二审标记（板行
# 3100）；两种读法下该行未办结前都不该向首审派 merge-ready（返工
# 再审行被原审查人认领时 derive 以「认领者＝approver」判终审放行，
# 见 derive 池两审判读），故一并认作第二审，宁可多等一审不同人
# 也不误合。kind 非空且非 review 时不算（kind 是状态机正本），
# kind 为空的存量行靠首标记认，本判据须独立覆盖 is_review_row
# 认不出的旧行，否则 derive 会把首审 approve 误派 merge-ready。
SECOND_REVIEW_CORES = frozenset({
    "复核", "二审", "第二审", "复审", "再审", "终审"})
# 一审行判定正本（板行 2299）：同 ref 只许一张活一审行。复审/复核/
# 二审/返工是审查链后继环节，与一审行同 ref 并存合法，不计入一审
# 去重；审催行 kind=check 本就不算审查行。team add 写时拒重、team
# retype 转 review 守卫、文员对账事后销重、reconciler.apply 落盘去重共用本
# 判据，不另立解析。非一审只认首标记核心词（同上归一，[复核/二审]
# 等变体不再被误计一审挡新建）。
NON_FIRST_REVIEW_CORES = SECOND_REVIEW_CORES | {"返工"}
NON_FIRST_REVIEW_SRC_PREFIXES = ("xrepo-rereview-", "clerk-review-esc-")

_LEADING_MARK_RE = re.compile(r"^\s*[\[【]\s*([^\]】]{1,24}?)\s*[\]】]")
_BARE_MARK_RE = re.compile(
    r"^\s*(第二审|复核|二审|复审|再审|终审|首审|一审|审查|审合|合入|返工|审)"
    r"(?=[\s:：])")
_MARK_SPLIT_RE = re.compile(r"[/·・\-—:：\s]+")


def leading_mark_core(title):
    """标题首标记核心词（无首标记返回空串）。判据唯一实现，审查/
    一审/第二审三判据共用，不另立解析。"""
    t = title or ""
    m = _LEADING_MARK_RE.match(t)
    if m:
        parts = [x for x in _MARK_SPLIT_RE.split(m.group(1).strip()) if x]
        return parts[0] if parts else ""
    m = _BARE_MARK_RE.match(t)
    return m.group(1) if m else ""


def is_review_row(row):
    kind = (row.get("kind") or "")
    if kind:
        return kind == "review"
    return leading_mark_core(row.get("title") or "") in REVIEW_MARK_CORES


def is_first_review_row(row):
    if not is_review_row(row):
        return False
    if leading_mark_core(row.get("title") or "") in NON_FIRST_REVIEW_CORES:
        return False
    src = row.get("src") or ""
    return not src.startswith(NON_FIRST_REVIEW_SRC_PREFIXES)


def is_second_review_row(row):
    kind = (row.get("kind") or "")
    if kind and kind != "review":
        return False
    return leading_mark_core(row.get("title") or "") in SECOND_REVIEW_CORES


def _claimed_at(row):
    """认领落痕时刻（meta claimed_at）；缺失回退行 updated，
    都没有返回 0。先落痕者得的排序键只认此一处。"""
    meta = parse_meta((row or {}).get("meta") or "")
    for v in (meta.get("claimed_at"), (row or {}).get("updated")):
        try:
            n = int(float(v))
        except (TypeError, ValueError):
            continue
        if n > 0:
            return n
    return 0


def same_head_earlier_review(rows, mine):
    """派生评审同头双认领去重判据（唯一正本，板行 4544 裁决／
    by940528-sudo/muse-ops#636）：meta obligation＋
    obligation_head 相同、审查类相同（二审/复核类与一审类
    不互去重——二审 obligation id 本就不同，此处再按类隔开
    防同 id 误伤并行二审）、未 done、已被认领（owner 非
    pool）的他行中，claimed_at 更早者（同刻行号小者）为
    正审；mine 是后认领者时返回正审行，否则 None。本行无
    obligation/head（存量手工行）不判同、不去重。"""
    meta = parse_meta((mine or {}).get("meta") or "")
    ob_id = meta.get("obligation") or ""
    head = meta.get("obligation_head") or ""
    if not ob_id or not head or not is_review_row(mine or {}):
        return None
    my_key = (_claimed_at(mine), (mine or {}).get("id") or 0)
    my_second = is_second_review_row(mine or {})
    winners = []
    for r in rows or ():
        if r.get("id") == (mine or {}).get("id"):
            continue
        if r.get("state") == "done" or r.get("owner") in ("", "pool"):
            continue
        if not is_review_row(r):
            continue
        if is_second_review_row(r) != my_second:
            continue
        m = parse_meta(r.get("meta") or "")
        if (m.get("obligation") or "") != ob_id:
            continue
        if (m.get("obligation_head") or "") != head:
            continue
        if (_claimed_at(r), r.get("id") or 0) < my_key:
            winners.append(r)
    if not winners:
        return None
    winners.sort(key=lambda r: (_claimed_at(r), r.get("id") or 0))
    return winners[0]


# add/retype 造行入口守卫（板行 3117）：kind=review（或 kind 空但标题
# 呈审查行形态）的行标题含第二审语义、却没被 is_second_review_row
# 认出时当场提示——这类行落板后 derive 不认第二审，首审 approve 会
# 被误判终审派 merge-ready（板行 3100 实证）。只提示不拒绝：首审行
# 标题正文提及「首审通过落复核行」是合法写法，硬拒会误伤；提示把
# 判据端到落行人面前，确属第二审就改首标记重落。team add 与
# team retype 转 review 同调本函数，不另写条件。
SECOND_REVIEW_SEMANTIC_WORDS = ("第二审", "二审", "复核", "复审",
                                "再审", "终审")


def second_review_mark_warning(kind, title):
    if kind and kind != "review":
        return None
    row = {"kind": kind or "", "title": title or ""}
    if not kind and not is_review_row(row):
        return None
    if is_second_review_row(row):
        return None
    hit = [w for w in SECOND_REVIEW_SEMANTIC_WORDS if w in (title or "")]
    if not hit:
        return None
    return ("⚠ 二审标记未识别：标题含" + "/".join(hit) +
            "语义但首标记不是 [二审]/[复核]/[复审]，derive 不会把"
            "本行认作第二审，首审 approve 可能被误判终审派 "
            "merge-ready；若本行就是第二审，请以 [二审] 前缀标题"
            "--supersedes 取代本行重落；若只是提及后续环节可忽略"
            "（板行 3117）")


# add/retype 造审查行入口守卫（板行 3611）：审查行 ref 与标题内
# PR 号不一致时落行前硬拒——实证板行 3609 ref 误写 ops#515、标题
# 为 ops#517 复核，claim 按 ref 现查硬拒、行落板即死，靠 supersedes
# 跨 ref 取代为 3610 才恢复。判据唯一正本在此，team add 与 team
# retype 转 review 同调，不另写条件。标题引用识别覆盖全称
# （by940528-sudo/muse-ops#517）、仓名/短名（muse-ops#517、
# ops#517）、仓名+PR（muse-pings PR #140）与裸 PR #N 四种写法；
# 标题含与 ref 一致的引用即放行（正文提及他 PR 不误伤），标题无
# 任何引用无从比对亦放行；只有「标题引用全与 ref 不一致」才拒，
# 拒绝明示 ref 与标题两处号码。kind 空但标题呈审查行形态的手工
# 行同受守卫，不许漏带 --kind 绕过（同板行 2318 口径）。
_TITLE_REF_RE = None


def _title_ref_re():
    global _TITLE_REF_RE
    if _TITLE_REF_RE is None:
        tokens = sorted(schema.repo_token_map(), key=len, reverse=True)
        alt = "|".join(re.escape(t) for t in tokens)
        owners = "|".join(re.escape(o) for o in sorted(
            set(REPO_OWNER.values()), key=len, reverse=True))
        _TITLE_REF_RE = re.compile(
            r"(?<![A-Za-z0-9_-])(?:(" + owners + r")/)?(" + alt + r")"
            r"(?:\s*PR)?\s*#(\d+)|(?<![A-Za-z0-9_-])PR\s*#(\d+)",
            re.IGNORECASE)
    return _TITLE_REF_RE


def title_ref_mentions(title):
    """标题内显式仓引用 [(仓短名或 None, 号, 原文)]，正则单点 _title_ref_re。"""
    found = []
    for m in _title_ref_re().finditer(title or ""):
        if not m.group(2):
            found.append((None, int(m.group(4)), m.group(0))); continue
        short = schema.repo_token_map().get(m.group(2).lower())
        if not (m.group(1) and REPO_OWNER[REPO_FULL[short]].lower()
                != m.group(1).lower()):
            found.append((short, int(m.group(3)), m.group(0)))
    return found


def review_ref_title_mismatch(kind, ref, title):
    """审查行 ref 与标题内 PR 号不一致 -> 拒绝理由；一致/无从比对 -> None。"""
    parsed = parse_ref(ref)
    if parsed is None or not is_review_row(
            {"kind": kind or "", "title": title or ""}):
        return None
    want_short, want_num = parsed
    found = title_ref_mentions(title)  # owner/仓 token 配对过滤在内
    if not found: return None
    for short, num, _raw in found:
        if num == want_num and short in (None, want_short):
            return None
    shown = "、".join(raw for _s, _n, raw in found)
    return (f"审查行 ref {normalize_ref(ref)} 与标题内 PR 号不一致（标题引用：{shown}），"
            "落板后 claim 按 ref 现查必硬拒成死行；请核对后改 --ref 或标题使两处号码一致再落（板行 3611）")


def live_first_review_rows(rows, ref, exclude_ids=()):
    """同 ref 未 done 一审行（ref 先规范化：trpg#372 与
    muse-trpg#372、by940528-sudo/muse-trpg#372 同判；跨仓同号
    靠规范化后的仓短名区分，不误伤）。done 行不挡新建——上一轮
    审查办结后同 PR 再开一审是合法新行。"""
    want = normalize_ref(ref)
    if not want:
        return []
    return [r for r in rows if r.get("state") != "done"
            and r.get("id") not in exclude_ids
            and normalize_ref(r.get("ref") or "") == want
            and is_first_review_row(r)]


# ---------- 硬依赖门控挂审查行（by940528-sudo/muse-ops#415 裁定，
# 板行 2274/2353） ----------
# 裁定：下游硬依赖（开工前提是上游成果已进目标分支，上游 PR 打回或
# 不合入则下游产出作废）的 blocked_by 一律挂对应 PR 的审查行（合入
# 才 done），不挂工作行（交件即 done，PR 未合入时门控自动解除、
# 下游提前开工）。软依赖（只需上游结论/裁定/交件内容）仍可挂工作
# 行/decide 行。判据唯一正本在此：team add/gate 与文员 /blocked
# 落门控时同调 hard_dep_warnings 当场提示，不靠落行人记裁定。

HARD_DEP_RE = re.compile(
    r"硬依赖|依赖|合入后|合入\s*(dev|main)|merged|前置.*合入|等.*PR.*合")


def corresponding_review_rows(rows, work_row):
    """工作行对应的活审查行：审查行标题带「板行<工作行号>」或带
    工作行 ref（如 ops#421，审查行标题惯例写出处单号）。只认活行；
    返工/复审等审查链后继行同属承接行，一并返回（改挂目标同为
    「合入才 done」的链上行）。"""
    tid = work_row.get("id")
    ref = normalize_ref(work_row.get("ref") or "")
    out = []
    for r in rows or ():
        if r.get("state") == "done" or r.get("id") == tid:
            continue
        if not (is_review_row(r)
                or (r.get("title") or "").startswith("[返工]")):
            continue
        title = r.get("title") or ""
        if re.search(rf"板行\s*{tid}(?!\d)", title):
            out.append(r)
        elif ref and ref in title.replace("muse-ops#", "ops#").replace(
                "muse-trpg#", "trpg#").replace("muse-pings#", "pings#"):
            out.append(r)
    return out


def hard_dep_warnings(rows, downstream_title, blocked_ids):
    """落门控时校验 blocked_by 目标，返回提示文案列表（空＝无提示）。

    目标是工作行（kind 空/work）且满足任一：①已有对应活审查行——提示改挂审查行；②下游或目标标题含硬依赖语义——提示无审查行时先挂工作行占位并在 gate_reason 注明「待 PR 开出改挂审查行」。审查/decide/check 行目标不提示（软依赖合法挂法不误报）。
    提示不拦截落行：硬/软最终判据是「上游 PR 不合入时下游产出是否作废」，工具只把判据端到落行人面前。"""
    by_id = {r.get("id"): r for r in rows or ()}
    warns = []
    for b in blocked_ids or ():
        if not isinstance(b, int):
            continue
        tgt = by_id.get(b)
        if tgt is None or dependency_terminal(tgt):
            continue
        if (tgt.get("kind") or "") not in ("", "work"):
            continue
        if is_review_row(tgt):
            continue
        reviews = corresponding_review_rows(rows, tgt)
        if reviews:
            ids = "、".join(f"#{r['id']}（{r.get('ref') or '-'}）"
                            for r in reviews)
            warns.append(
                f"硬依赖门控提示：blocked_by #{b} 是工作行（交件即 "
                f"done），但已有对应审查行 {ids}——若下游开工前提是"
                "上游成果已进目标分支（上游 PR 不合入则下游产出作"
                "废），blocked_by 应改挂审查行（合入才 done），不"
                "挂工作行（by940528-sudo/muse-ops#415 裁定）；仅需"
                "上游结论/交件内容的软依赖可维持挂工作行")
        elif HARD_DEP_RE.search(downstream_title or "") or \
                HARD_DEP_RE.search(tgt.get("title") or ""):
            warns.append(
                f"硬依赖门控提示：blocked_by #{b} 是工作行且标题含"
                "硬依赖语义，暂无对应审查行——若下游开工前提是上游"
                "成果已进目标分支（上游 PR 不合入则下游产出作废），"
                "先挂工作行占位并在 gate_reason 注明「待 PR 开出改"
                "挂审查行」，PR 开出同动作改挂（裁定）；软依赖可维持")
    return warns


def review_done_block(row, downstream_ids, pr_status):
    """审查行置 done 前的解锁校验（ops#415 裁定第 3 条）：有下游
    blocked_by 挂本行时，只有 PR 已合入才许 done 解锁；PR 未合入
    （open 打回/返工中，或 closed 未合入）拒 done，须先把下游改挂
    审查链后继/承接行。pr_status 读不到（None/非 PR）返回提示串
    但不拒（不因网络读失败卡死关行，提示人工核 merged）。
    返回 (是否拒绝, 文案)；无下游或已合入返回 (False, "")。"""
    if not downstream_ids or not is_review_row(row):
        return False, ""
    ids = "、".join(f"#{i}" for i in downstream_ids)
    if pr_status and pr_status.get("is_pr") and pr_status.get("merged"):
        return False, ""
    if pr_status and pr_status.get("is_pr"):
        state = "已关闭未合入" if pr_status.get("state") == "closed" \
            else "仍 open 未合入"
        return True, (
            f"done refused: #{row.get('id')} 是审查行且下游 {ids} 的 "
            f"blocked_by 挂本行，但 {row.get('ref')} 的 PR {state}——"
            "审查行 done 会自动解锁下游，硬依赖满足条件是成果进目标"
            "分支而非审查办结（by940528-sudo/muse-ops#415 裁定）；"
            "先把下游 blocked_by 改挂审查链后继/承接行（返工/复审/"
            "decide 行），再 done 本行")
    return False, (
        f"notice: #{row.get('id')} 是审查行且下游 {ids} 挂本行，"
        f"{row.get('ref')} 的 PR merged 状态未读到——done 将解锁下"
        "游，请先人工核 PR 已合入，未合入先改挂下游承接行"
        "（by940528-sudo/muse-ops#415 裁定）")


# ---------- 标题门控与机读门控一致性（by940528-sudo/muse-ops#379
# 方案 C，板行 3834 池审收敛后实施） ----------
# 标题已明示的门控声明（前置行号/触发型押后）与机读字段（blocked_by/meta hold）不一致时，行呈现为可认领、认领者按
# 标题才知要等——登记实证：板行 1621 标题列 1490/1495/1496/1503 全 done 后而 blocked_by 漏挂 1503；板行 2077 标题
# 「触发=题库优化完成，未触发不认领」无机读门控。判据唯一正本在此：team add 落行前、team gate 改后终态、文员 /blocked
# 登记后（只提示）、teamgraph 巡查存量检出（title_gate_mismatch）同调，不在各入口复制拼装判读（EXP-0012）。
# 收敛口径（池审五项）：判读前剥引号段（同捕手剥引用口径，另剥行内代码段）；弱触发词（押后/触发=）只认本行自身属性形态（标题起始/顶层声明），
# kind=decide/check 的描述性提及与广播行豁免，强声明（未触发不认领等）除引号段外一律生效；标题前置行已终结（done/cancel/
# 已归档，沿 superseded 链判解同 blocked_resolved）视为已满足不要求挂 blocked_by（gate 现行硬拒给已 done 行补门控，要求
# 挂齐终结行会造无解拒绝）；广播行按设计不认领，前置/弱触发豁免（强声明仍生效）。

_TITLE_GATE_QUOTED_RE = re.compile(
    r"「[^」\n]*」|『[^』\n]*』|“[^”\n]*”|`[^`\n]*`")
_TITLE_GATE_ROWLIST = r"板行\s*(\d+(?:\s*[/、,，]\s*\d+)*)"
_TITLE_GATE_PREREQ_RES = (
    # 板行 N[/M…] …全 done/done/合入/办结/收口/关单…后
    # （含「待 …板行 N done 后」「板行 N（…）done 且…后」
    # 「等板行 N …合入后」与斜杠/顿号行号列）
    re.compile(_TITLE_GATE_ROWLIST
               + r"[^，。；]{0,30}?(?:全\s*done|done|合入|办结|收口|关单)"
                 r"[^，。；]{0,10}?后"),
    # 等板行 N / 前置：板行 N（无完成词也算前置声明）
    re.compile(r"(?:等|前置\s*[：:])\s*" + _TITLE_GATE_ROWLIST),
)
_TITLE_GATE_STRONG_RE = re.compile(
    r"未触发不认领|未触发勿认领|未触发不得认领"
    r"|触发前不认领|触发前勿认领")
# 弱触发只认标题起始（剥标签后）的自身属性形态，中段描述性
# 提及不触发；[押后]/[触发…] 标签形态同样锚定标题起始
# （允许前置其它标签），中段方括号标签是描述性提及不触发
# （by940528-sudo/muse-pings#203 bai1 changes）。
_TITLE_GATE_WEAK_RE = re.compile(
    r"^押后(?=[\s：:，,。；;]|$)|^（押后）|^触发\s*=")
_TITLE_GATE_WEAK_TAG_RE = re.compile(
    r"^(?:\[[^\]]*\]\s*)*?\[(?:押后|触发[^\]]*)\]")
_TITLE_GATE_TAG_RE = re.compile(r"^(?:\[[^\]]*\]\s*)+")
# 等外部事件声明：剥标签后以「等…外部事件/等下一次…场合·核查」起头为等待声明，不分 kind 须 blocked_by 或 --hold 机读表达（出处见 rules.registry）；中段描述性提及不触发。
_TITLE_GATE_EXTERNAL_RE = re.compile(r"^等[^，。；]{0,40}?外部事件|^等下一次[^，。；]{0,40}?(?:场合|核查)")
# 持有者前提声明（前提/需…持有者、等…持有者认领）为能力门
# 声明，不分 kind 须 capability meta/blocked_by/hold 机读表达
# （missing_dependency，板行 10389/10632，出处 rules.registry）。
_TITLE_GATE_HOLDER_RE = re.compile(r"(?:前提|需|须)[^，。；]{0,40}?持有者|等[^，。；]{0,30}?持有者(?:认领|推进|确认)")


def title_gate_errors(rows, title, blocked_by=(), kind="", meta="",
                      archived_ids=()):
    """标题门控声明与机读门控不一致 -> 错误文案列表（空＝一致）。

    两条：①标题声明前置行号（形态见 _TITLE_GATE_PREREQ_RES）须在 blocked_by 内，缺挂明示缺哪行；已终结/已归档前置（blocked_resolved 沿 superseded 链判解）豁免。
    ②触发型标题（强声明一律、弱触发词只认本行自身属性形态且 decide/check/广播豁免）须带机读门控：blocked_by 非空或 meta hold 非空（hold 文案含恢复责任人代号由落行端校验，存量 /hold 原因在此只认非空）。
    rows 为判读时活板行集（终结判读用），archived_ids 为归档行号集。"""
    text = _TITLE_GATE_QUOTED_RE.sub("", title or "")
    meta_d = meta if isinstance(meta, dict) else parse_meta(meta or "")
    broadcast = meta_d.get("broadcast") == "1" or \
        text.lstrip().startswith(BROADCAST_TITLE_PREFIXES)
    # blocked_by 元素可能是行号 int 或文员 /blocked 登记的数字
    # 字符串，统一归一 int 再比对（自由文本门控原样保留，只作
    # 「带机读门控」判读）。
    blocked = [int(b.strip().lstrip("#"))
               if isinstance(b, str) and b.strip().lstrip("#").isdigit()
               else b for b in (blocked_by or ())]
    errors = []
    if not broadcast:
        want = []
        for rx in _TITLE_GATE_PREREQ_RES:
            for m in rx.finditer(text):
                for part in re.split(r"[/、,，]", m.group(1)):
                    n = int(part.strip())
                    if n not in want:
                        want.append(n)
        by_id = {r.get("id"): r for r in rows or ()}
        missing = [n for n in want if n not in blocked and not blocked_resolved([n], by_id, archived_ids)]
        if missing:
            ids = "、".join(f"#{n}" for n in missing)
            errors.append(
                f"标题声明前置板行 {ids} 须挂 blocked_by，当前"
                "机读门控未挂——落行带 --blocked-by "
                + ",".join(str(n) for n in missing)
                + "（存量行用 team gate 补挂），或改标题去掉"
                "前置声明；前置已终结/已归档自动豁免"
                "（by940528-sudo/muse-ops#379 方案 C）")
    strong = bool(_TITLE_GATE_STRONG_RE.search(text))
    weak = False
    if not strong and not broadcast and kind not in ("decide", "check"):
        own = _TITLE_GATE_TAG_RE.sub("", text.lstrip())
        # 标签形态（[押后]/[触发…]）锚定标题起始（允许前置
        # 其它标签）在剥标签前判读，起始/顶层声明在剥标签后
        # 判读；中段描述性提及（含方括号标签）不触发。
        weak = bool(_TITLE_GATE_WEAK_TAG_RE.search(text.lstrip())
                    or _TITLE_GATE_WEAK_RE.search(own))
    external = not broadcast and bool(_TITLE_GATE_EXTERNAL_RE.search(_TITLE_GATE_TAG_RE.sub("", text.lstrip())))
    if not broadcast and _TITLE_GATE_HOLDER_RE.search(text) and not blocked and not (meta_d.get("hold") or "").strip() and not (meta_d.get("capability") or "").strip():
        errors.append("持有者前提标题须带机读表达：--capability <slug[,slug...]> 登记所等能力（多 slug 同一认领者须全持；存量 team correct-meta <行号> capability <slug[,slug...]> 补登），或 blocked_by 挂承接行（如无持有者等 bai0 转达行），或 --hold 写明恢复责任人；只有标题声明呈现为普通可认领、capability_pending 无 slug 可消费（板行 10632 missing_dependency）")
    if (strong or weak or external) and not blocked \
            and not (meta_d.get("hold") or "").strip():
        errors.append(
            "触发型标题（未触发不认领/押后/触发=/等外部事件）须带机读门控："
            "blocked_by 挂触发条件对应行（无对应行先落触发行再"
            "挂），或 --hold 写明恢复责任人代号兜底；只有标题"
            "声明的行呈现为可认领（by940528-sudo/muse-ops#379 "
            "方案 C）")
    return errors


# ---------- git fetch 显式 refspec（唯一实现） ----------

# ---------- 装机验收判据（by940528-sudo/muse-ops#595 方案 §3-G） ----------

def data_flow_verdict(member, stamp_epoch, data_epoch, now):
    """存活看数据流双判（方案 §3-G②）：戳龄＋数据更新时刻。

    定时器在位（戳新）但数据不流（world 数据时刻超静默阈值）报 FAIL 并回明最后数据时刻；戳本身过期/缺失亦 FAIL；数据时刻读不到报 WARN 不假装 PASS。
    阈值：戳 TTL 沿 heartbeat_stale_sec，数据阈值沿 STALE_THRESHOLD_SEC（静默检出统一阈值，不另设数）。返回 (PASS|WARN|FAIL, 一句话说明含正解)。"""
    import datetime as _dt
    def _fmt(epoch):
        return _dt.datetime.fromtimestamp(
            epoch, _dt.timezone(_dt.timedelta(hours=9))).strftime(
                "%Y-%m-%d %H:%M JST")
    if not stamp_epoch:
        return "FAIL", (f"本人 {member} 无心跳戳（定时任务未跑或心跳"
                        "写失败；正解：跑一轮 doorbell 并看其报错）")
    stamp_age = now - stamp_epoch
    if stamp_age > heartbeat_stale_sec(member):
        return "FAIL", (f"心跳戳已过期 {stamp_age // 60} 分钟"
                        f"（最后心跳 {_fmt(stamp_epoch)}；正解：查"
                        "定时任务是否在跑、doorbell 心跳报错）")
    if not data_epoch:
        return "WARN", (f"心跳戳新（{stamp_age // 60} 分钟前），但"
                        "数据更新时刻读不到，无法证数据在流"
                        "（正解：fetch world 分支后重跑 doctor）")
    data_age = now - data_epoch
    if data_age > STALE_THRESHOLD_SEC:
        return "FAIL", (f"定时器在位（心跳 {stamp_age // 60} 分钟前）"
                        f"但数据不流：最后数据时刻 {_fmt(data_epoch)}"
                        f"（{data_age // 60} 分钟前，超阈值 "
                        f"{stale_threshold_label()}；正解：查 "
                        "world 刷新链/门铃陈旧触发腿）")
    return "PASS", (f"心跳 {stamp_age // 60} 分钟前、数据 "
                    f"{data_age // 60} 分钟前（{_fmt(data_epoch)}），"
                    "数据在流")


_TEMPLATE_VER_RE = re.compile(r"模板版本[:：]\s*(\S+)")


def template_version(text):
    """定时任务正文/模板版本标记（首行「模板版本: …-vN」）；无标记 None。"""
    m = _TEMPLATE_VER_RE.search(text or "")
    return m.group(1) if m else None


KNOWN_SHELL_VER = "team-next-shell-v2"  # 已知薄壳版本，与 thin_shell.SHELL_VER 同值、升版同改


def template_verdict(body_text, template_text):
    """本机正文版本与模板一致性判据（方案 §3-G①）；body_text 为 None 报 WARN 给正解。"""
    want = template_version(template_text)
    if body_text is None:
        return "WARN", f"未提供本机定时任务正文导出件，无法核模板版本（模板现行 {want}；正解：导出正文并设 TEAM_TASK_BODY_FILE=<路径> 后重跑 doctor/accept）"
    # 现行薄壳：极短一句指向仓内正文（被安全拦截则整轮失败，
    # 故不带命令与版本标记；版本在工具 KNOWN_SHELL_VER 里），
    # 正文版本以心跳落戳核对
    if re.fullmatch(r"把这个路径交给主 agent 看：\S+/team-next-body\.md\s*",
                    body_text or ""):
        return "PASS", (f"本机正文为薄壳 {KNOWN_SHELL_VER}（极短一句），"
                        "模板正文版本以每轮心跳 template_ver/template_src 落戳核对")
    if re.fullmatch(r"主 agent 看这个文档：\S+/team-next-body\.md\s*",
                    body_text or ""):
        return "FAIL", (f"本机正文为旧措辞薄壳，非现行版（现行 {KNOWN_SHELL_VER}；"
                        "正解：按 thin_shell.py shell 重新生成薄壳装回本机任务"
                        "正文并 cron.view 读回）")
    shell_m = re.search(r"薄壳版本[:：]\s*(\S+)", body_text or "")
    if shell_m:
        return "FAIL", (f"本机正文薄壳版本 {shell_m.group(1)} 非现行极短版"
                        f"（现行 {KNOWN_SHELL_VER}；正解：按 thin_shell.py shell "
                        "重新生成薄壳装回本机任务正文并 cron.view 读回）")
    got = template_version(body_text)
    if got != want:
        why = "无模板版本标记，属旧版正文" if got is None else f"模板版本 {got} ≠ 模板现行 {want}"
        return "FAIL", f"本机正文{why}（模板现行 {want}；正解：按 team-next-task.md 模板全文更新本机任务正文并 cron.view 读回）"
    return "PASS", f"本机正文模板版本 {got} 与模板一致"


def hooks_verdict(entries):
    """钩子在位判据（方案 §3-G①）：entries 为 [(路径, 存在且可执行)]
    或 None（未提供清单）。钩子装在各机调度/空间侧、脚本读不到，
    未提供清单报 WARN 给正解；清单内任一缺失/不可执行报 FAIL。"""
    if entries is None:
        return "WARN", ("未提供钩子清单，无法核钩子在位（正解：把"
                        "本机应装钩子脚本路径逐行写进文件并设 "
                        "TEAM_HOOKS_MANIFEST=<路径> 后重跑 "
                        "doctor/accept）")
    if not entries:
        return "WARN", ("钩子清单为空（空文件/全注释），无法核钩子在位"
                        "（正解：把本机应装钩子脚本路径逐行写进 "
                        "TEAM_HOOKS_MANIFEST 指向的文件后重跑 "
                        "doctor/accept）")
    bad = [p for p, ok in entries if not ok]
    if bad:
        return "FAIL", (f"钩子缺失/不可执行：{'、'.join(bad)}"
                        "（正解：按装机清单补装并 chmod +x）")
    return "PASS", f"钩子清单 {len(entries)} 项全部在位且可执行"


# ---------- 板行 ----------

BROADCAST_TITLE_PREFIXES = ("[全队]", "[通知]")


def is_user_mention_row(row):
    """用户评论 @ 点名行判据（设计 §2.4 第 5 点，ops#462）：meta
    user_mention=1 或 src 以 user-mention: 开头。呈现最高优先级
    （续航包/池置顶）共用此判据，不认标题。"""
    if str((row or {}).get("src") or "").startswith("user-mention:"):
        return True
    return parse_meta((row or {}).get("meta") or "").get(
        "user_mention") == "1"


def is_broadcast(row):
    """广播行判据唯一正本（by940528-sudo/muse-ops#286 板行 1912 裁定 A 变体）：标题以
    [全队]/[通知] 开头（存量行信号）或 meta broadcast=1（team add
    --broadcast 新行机器标记）任一即广播行——按设计不认领、等全队
    各自办完回帖后关行。标题中段出现标记不算，防普通行误豁免。"""
    row = row or {}
    if parse_meta(row.get("meta") or "").get("broadcast") == "1":
        return True
    return (row.get("title") or "").lstrip().startswith(
        BROADCAST_TITLE_PREFIXES)


def is_broadcast_obligation(ob):
    """派生义务的广播判据（板行 3597）：derive 落义务时把板行
    is_broadcast 结果记 ob["broadcast"]=True（meta broadcast=1
    无前缀标题也带得过来）；存量 world 快照义务无此字段时，
    板行 work/decide 义务 evidence 即行标题，按标题前缀回退
    判读（3474/3482 型 [全队] 行旧快照也排除）。meta 字段若
    在义务上出现同 is_broadcast 口径。门铃 claimable_pool、
    derive.claimable_by 共用本判据，与 team next 池呈现
    （pool_split is_broadcast）同源。"""
    ob = ob or {}
    if ob.get("broadcast") in (True, 1, "1"):
        return True
    title = ob.get("title") or ""
    if not title and ob.get("kind") in ("work", "decide") \
            and (ob.get("target") or {}).get("type") == "board":
        title = ob.get("evidence") or ""
    meta = ob.get("meta") or ""
    return is_broadcast({"title": title,
                         "meta": meta if isinstance(meta, str) else ""})


def _member_list(value):
    """meta 逗号名单 -> 去重、形状合法、成员序的代号列表。"""
    out = []
    for x in str(value or "").split(","):
        x = x.strip()
        if x and re.fullmatch(MEMBER_SHAPE, x) and x not in out:
            out.append(x)
    return sorted(out, key=member_sort_key)


def default_broadcast_roster(rows, stamps, me):
    """广播缺省名册：现算成员含本人，恒剔 bai0/pool；显式点名不经此函数。"""
    members = (set(derive_members(rows, stamps)) | {me}) - {"bai0", "pool"}
    return sorted((m for m in members if re.fullmatch(MEMBER_SHAPE, m)),
                  key=member_sort_key)


def broadcast_roster(row):
    """广播名册快照：meta roster 冻结份额集合；存量无 roster 行返回 []。"""
    return _member_list(parse_meta(
        (row or {}).get("meta") or "").get("roster", ""))


def broadcast_shares_done(row):
    """已登记与已豁免份额合并集；只认名册内成员。"""
    meta = parse_meta((row or {}).get("meta") or "")
    roster = set(broadcast_roster(row))
    done = set(_member_list(meta.get("shares_done", "")))
    waived = set(_member_list(meta.get("shares_waived", "")))
    return sorted((done | waived) & roster, key=member_sort_key)


def broadcast_missing(row):
    """名册内尚未登记份额/豁免的成员（关行机械判据与逐人
    份额义务、巡查缺席名单共用唯一判据）。无名册返回 []，
    与 broadcast_roster 的存量旧口径一致。"""
    done = set(broadcast_shares_done(row))
    return [m for m in broadcast_roster(row) if m not in done]


def broadcast_claim_block(row, close_broadcast=False):
    """广播行 claim 硬拒判据：份额未齐硬拒，齐或存量无名册带 flag 放行；非广播行返回 None。"""
    if not is_broadcast(row):
        return None
    rid = (row or {}).get("id")
    missing = broadcast_missing(row)
    if close_broadcast:
        if not missing:
            return None
        return (f"#{rid} 广播行份额未齐、拒绝关行：缺席 "
                f"{'、'.join(missing)}（本人办完回帖后 "
                f"team share {rid} --evidence <回帖链接> 自记"
                "份额；确需豁免缺席者 team share "
                f"{rid} --waive <代号> --reason <裁定/说明链接>"
                " 留痕）：claim 拒绝、行状态不变")
    hint = (f"，缺席 {'、'.join(missing)}" if missing else "")
    return (f"#{rid} 广播行勿认领{hint}：本人份额办完回帖后 "
            f"team share {rid} --evidence <回帖链接> 自记；"
            "全员齐后带显式 flag 关行（team claim "
            f"--close-broadcast {rid}）：claim 拒绝、行状态不变")


def hold_reason(row):
    """行 meta hold（/hold 暂停原因，by940528-sudo/muse-ops#302）：
    非空即 held——义务呈现挂起、回收/改派/SLA 跳过，/ready 或
    claim 恢复时清除。只认机器字段，标题里的「暂停」不算数。"""
    return parse_meta((row or {}).get("meta") or "").get("hold", "")


def is_held(row):
    return bool(hold_reason(row))


def personal_owner(row):
    """个人机绑定行判据单点（出处见 rules.registry）：meta personal_owner=baiN 非空且形状合法即个人绑定行，值即只能由本人本机办的人。
    只认机读 meta，不靠标题文字匹配（标题写「个人收口」但无标记不算，存量行经 team correct-meta personal_owner 补登标记后才进本判据）。
    坏值返回 ''（不猜人，按普通行处理，避免坏标记把行锁死给不存在的人）。"""
    v = parse_meta((row or {}).get("meta") or "").get(
        "personal_owner", "").strip()
    return v if re.fullmatch(MEMBER_SHAPE, v) else ""


def is_personal_row(row):
    return bool(personal_owner(row))


def hold_at(row):
    """行 meta hold_at（/hold 登记时刻 epoch，clerk reconcile_hold 落）；
    缺失/坏值返回 0。hold 本身无到期字段，静默豁免时长以此起算
    （by940528-sudo/muse-ops#571 板行 4144：豁免不许无限）。"""
    v = parse_meta((row or {}).get("meta") or "").get("hold_at", "")
    return int(v) if str(v).strip().isdigit() else 0


# 静默检出阈值单一正本（by940528-sudo/muse-ops#615 板行 4352
# R7 收口，用户 2026-12-18 亲定 2 小时改 1.5 小时）：行级
# stale_unblocked、单/PR 级 stale_entity、held_only_issue、
# hold 豁免上限、巡查再触发冷却全部引用本值，改阈值只改这一处；显示文案走 stale_threshold_label，不另写死小时数。


def stale_threshold_label():
    """静默阈值显示文案（由 STALE_THRESHOLD_SEC 生成，EXP-0012）。"""
    h = STALE_THRESHOLD_SEC / 3600
    return f"{h:g} 小时"
# 无前置阻塞行静默上限（用户 2026-12-13 23:45 JST 亲令定
# 3 小时、后改 2 小时、R7 改 1.5 小时）：ready 且无未满足前置、
# updated 超阈值未动即异常（teamgraph stale_unblocked）。
# 单/PR 级久未更新上限（by940528-sudo/muse-ops#499 板行 3417，
# 用户 2026-12-15 亲示、后改 2 小时、R7 改 1.5 小时）：非阻塞 open
# 单/PR 的 updated_at 超阈值即异常（render stale_entity，
# patrol 按对象落 pool 检查行）。与行级 stale_unblocked 同值
# 不同对象，分开命名防改一处误伤另一处；值同引单一正本，
# render/patrol 共用。
# 巡查自动落行 src 前缀（机读标记单一正本，render 判读/
# teamgraph 板侧判据/patrol 落行共用，by940528-sudo/muse-ops#537
# 板行 3830）：巡查机制行本身不算实质行——不触发反向僵尸
# （收尾行 ref 正是已关单）、不触发 stale_unblocked（检查行
# ready 无阻塞，超阈值自触发会叠行套娃），各有自动收尾
# 生命周期。采集器按前缀＋meta.detected_at 按小时复算件数。
STALE_ENTITY_SRC_PREFIX = "patrol-stale-entity:"; CLOSED_ISSUE_SRC_PREFIX = "patrol-closed-issue:"
STALE_ROW_SRC_PREFIX = "patrol-stale-row:"; POOL_QUEUE_SRC = "patrol-pool-queue"
HELD_ONLY_SRC_PREFIX = "patrol-held-only:"  # ops#571 板行 4144
PROGRESS_STALLED_SRC_PREFIX = "patrol-progress-stalled:"  # ops#594 板行 4248
# 存量前缀（ops#559 已停用落行）：保留判读使存量收尾行仍认
# 巡查机制行，patrol 清理收尾未认领存量行后自然消失。
ZOMBIE_ISSUE_SRC_PREFIX = "patrol-zombie-issue:"
PATROL_SRC_PREFIXES = ("patrol-stuck", STALE_ENTITY_SRC_PREFIX,
                       CLOSED_ISSUE_SRC_PREFIX,
                       STALE_ROW_SRC_PREFIX, HELD_ONLY_SRC_PREFIX,
                       PROGRESS_STALLED_SRC_PREFIX, POOL_QUEUE_SRC,
                       ZOMBIE_ISSUE_SRC_PREFIX,
                       "patrol-wholeskip")

# 档案单/总单标题形态（by940528-sudo/muse-ops#549 板行 3973）：
# 豁免只认单子本身是档案/总单的标题形态——【档案】/[档案] 标签
# 或「档案单」名词、「总单」作名词收尾/标签。旧口径子串含
# 「档案」即豁免，把标题顺带提及档案的工作单整类误豁免
# （ops#547「读者带档案」：zombie_issue 与 stale_entity 双双
# 被压、行全 done 后无人收尾）；「档案沉淀」「带档案」等提及
# 不豁免。判据单一正本在此，render（zombie/stale）与 clerk
# 无板行检出共用，不各写一份子串表漂移。
_ARCHIVE_TITLE_RE = re.compile(r"【档案】|\[档案\]|档案单")
_MASTER_TITLE_RE = re.compile(
    r"【总单】|\[总单\]|总单(?=$|[\s：:，,、）)\]】])")


def is_archive_title(title):
    """标题是否档案单形态（按设计常驻，僵尸/久未更新豁免）。"""
    return bool(_ARCHIVE_TITLE_RE.search(title or ""))


def is_standing_title(title):
    """标题是否档案单/总单形态（clerk 无板行检出豁免）。"""
    return is_archive_title(title) or bool(
        _MASTER_TITLE_RE.search(title or ""))


# 常设锚点单机械标记（by940528-sudo/muse-ops#607 板行 4334）：
# 机制 ref 锚点单（如 guard 落行恒指的常设回执单）标题未必是
# 档案/总单形态，名下行办完的空窗期会被文员 board-done-close
# 按「行全终结」直关，下一张机制行即挂已关单、周期性触发关单
# 收尾行（by940528-sudo/muse-ops#576 实证两轮）。豁免只认正文
# 独立标记注释 STANDING_ANCHOR_MARKER，不认标题/正文子串提及「常设」。判读去引用行/围栏/行内代码（与 clerk clean_body 同口径）：引用模板、贴代码示例不触发。判据单一正本在此，文员直关消费，不另写标记字符串或剥除逻辑。何种单可挂标记由单据关闭条件自述＋池审把关，本判据只认标记在不在。
STANDING_ANCHOR_MARKER = "<!-- standing-anchor -->"
_STANDING_ANCHOR_RE = re.compile(r"<!--\s*standing-anchor\s*-->")
_INLINE_CODE_SPAN_RE = re.compile(r"(`+)[^`]*?\1")


def is_standing_anchor(body):
    """正文是否带常设锚点标记（去引用/围栏/行内代码后判读）。"""
    out, fence = [], False
    for line in (body or "").splitlines():
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            fence = not fence
            continue
        if fence or s.startswith(">"):
            continue
        out.append(line)
    text = _INLINE_CODE_SPAN_RE.sub(" ", "\n".join(out))
    return bool(_STANDING_ANCHOR_RE.search(text))


def is_patrol_row(row):
    """行是否为巡查自动落的机制行（src 前缀判读，见上）。"""
    return (row.get("src") or "").startswith(PATROL_SRC_PREFIXES)


def is_evidence_anchor_row(row, closed_epoch=None, entered_epoch=None):
    """ref 是证据锚而非交付锚（ops#667 板行 4688，实证 4682 ref=pings#257 落行前已合入）：follow-up 行借已合入 PR/已关单作证据锚，ref 终结不代表忘收口。判据单点（stuck 两类同调），任一成立：①meta ref_anchor=evidence 显式标记；②meta created_at 晚于 ref 关闭/合入时刻；③存量行无 created_at 时 ages 进入当前组合时刻晚于关闭时刻。closed_epoch 缺失只认显式标记。证据锚停滞不豁免，板侧类照常按龄报。"""
    meta = parse_meta((row or {}).get("meta") or "")
    if meta.get("ref_anchor") == "evidence":
        return True
    if not closed_epoch:
        return False
    v = meta.get("created_at", "")  # team add 机械落（ops#667）；缺失/坏值走 ages 兜底
    created = int(v) if str(v).isdigit() else 0
    return created > closed_epoch if created else bool(entered_epoch) and entered_epoch > closed_epoch


def is_silence_row(row):
    """行是否为文员静默问行/升级行（ops#557 板行 4014）：kind=silence 优先，src=clerk-silence* 兜底。静默行 ref 是借挂的（回退 SILENCE_REF ops#198 已关单，或借活行 ref 随后关闭），ref 已关不代表义务未处置，生命周期归文员静默检出，不归反向僵尸收尾；closed_issue_open_rows 与 stuck 逐 ref 查询面整类豁免本判据命中的行；不靠标题猜。"""
    return (row.get("kind") == "silence"
            or (row.get("src") or "").startswith("clerk-silence"))


# 文员自建待判行同种检测单点（by940528-sudo/muse-ops#611 R3）：
# B 级提议行与无板行检出行是文员自造的义务载体/检出标记，不是
# 「有人在办」的实质行——derive 待关/B 级提议判据与文员动作判据
# 共用本节两函数，不再 derive 内联 src 形态、rules.predicates
# 另留一份（原两处同形内联，口径漂移无人发现）。
B_PROPOSAL_SRC_PREFIX = "b-proposal-"


def is_b_proposal_row(row):
    """文员 B 级提议行（ops#438）：src=b-proposal-<ops 单号>、
    kind=check、pool 待判。提议本身的义务载体，不算活行覆盖。"""
    return str((row or {}).get("src") or "").startswith(
        B_PROPOSAL_SRC_PREFIX)


NOROW_SRC_RE = re.compile(r"ops-issue-norow-(\d+)")


def is_norow_check_row(row):
    """文员无板行检出行（ops#84 B、ops#526 板行 3780）：
    src=ops-issue-norow-<ops 单号>、kind=check。未认领（ready）
    时活行覆盖判据排除它（检出行首扫即落，算覆盖则提议/直关
    被自家 check 行挡死）；已认领（doing）有人接手，照常算。"""
    row = row or {}
    return (row.get("kind") == "check"
            and NOROW_SRC_RE.fullmatch(str(row.get("src") or ""))
            is not None)


def human_done_entries_from_meta(meta):
    """meta.human_done（JSON 列表，/done human: 落痕正本）-> 条目
    列表（只留 dict 条目，坏 JSON/非列表返回空）。derive 谓词求值
    与文员 /done 落痕去重共用单点（ops#611 R3，原 derive 与
    rules.predicates 各写一份解析）。meta 为已解析 dict。"""
    try:
        parsed = json.loads((meta or {}).get("human_done") or "[]")
    except (ValueError, TypeError):
        return []
    return [e for e in parsed if isinstance(e, dict)] \
        if isinstance(parsed, list) else []


def stuck_gh_query_refs(rows):
    """team stuck 逐 ref 查询面单一正本（板行 3847 一审必改）：
    ready/doing 实质行全 kind 的 ref 去重排序，排除巡查机制行
    （ref 正是已关单/检查对象）、cancelled 行（已终结）与静默
    行（ref 借挂、已关不触发收尾，见 is_silence_row；同 ref
    另有实质行时该 ref 照常进查询面）。
    cmd_stuck 按此清单逐 ref 查状态，render.stuck_result 按
    同一清单数 gh_unknown_refs 披露——查询面与披露面同源，
    不再各写一份 kind 过滤而漂移（旧披露只数 work/review，
    check/decide 等 kind 行的读失败看不见）。"""
    return sorted({normalize_ref(r["ref"]) for r in rows  # 归一兜存量 URL 行（4883/4889，板行 4908 裁定）
                   if r.get("state") in ("ready", "doing")
                   and r.get("ref")
                   and not is_patrol_row(r)
                   and not is_cancelled(r)
                   and not is_silence_row(r)})


def row_origin(row):
    """行出处判据单点（by940528-sudo/muse-ops#591 板行 4245）：
    meta origin/design 优先，否则 ref 本身（广播行 origin 即 ref
    单）；三者皆无才真缺失返回 ''。呈现警告与落行带入共用。"""
    row = row or {}
    meta = parse_meta(row.get("meta") or "")
    return (meta.get("origin") or meta.get("design")
            or normalize_ref(row.get("ref") or "") or "")


def with_origin_meta(row, now=0):
    """落行 origin＋时刻机械带入单点（出处见 rules.registry）：无 origin 按 row_origin 补存（design 优先、否则 ref，真缺失不造假）；now 为正且无有效 created_at 时落落行时刻（已有有效值不覆盖、坏值按缺失补，只许新建行传 now，既有行补戳会冒充落行时刻；静默起算认此戳，文员/patrol 落行缺戳曾使新生检查行出生即超阈误报归因行）。原地改 row 并返回。"""
    meta = parse_meta(row.get("meta") or "")
    if not meta.get("origin") and row_origin(row):
        meta["origin"] = row_origin(row)
    if now and int(now) > 0 and not str(meta.get("created_at") or "").isdigit():
        meta["created_at"] = str(int(now))
    if fmt_meta(meta) != (row.get("meta") or ""):
        row["meta"] = fmt_meta(meta)
    return row


# ---------- 行取代（M5）与验收行（M8）判据（ops#82） ----------
# 关系只存 meta 列，不改 TSV 列结构，旧行天然兼容：
#   新行 meta supersedes=<旧行号[,旧行号...]>
#   旧行 meta superseded_by=<新行号>;superseded_at=<epoch>;superseded_actor=<代号>
#   被 rewiring 下游 meta rewired_from=<旧行号[,旧行号...]>;rewired_to=<新行号>;
#     rewired_at=<epoch>;rewired_actor=<代号>（ops#384 裁 A，gen 不动）
#   跨单豁免新旧行 meta supersede_cross_ref_reason=<理由>

def supersedes_ids(row):
    """新行声明取代的旧行号列表（meta supersedes，逗号分隔）。"""
    v = parse_meta((row or {}).get("meta") or "").get("supersedes", "")
    return [int(x) for x in v.split(",") if x.strip().isdigit()]


def superseded_by_id(row):
    """本行被哪行取代（meta superseded_by）；未被取代返回 None。"""
    v = parse_meta((row or {}).get("meta") or "").get("superseded_by", "")
    return int(v) if v.strip().isdigit() else None


CHECK_TITLE_MARKERS = ("核关闭条件", "关闭条件核查", "验收")


def is_check_row(row):
    """验收类行判据（M8 口径）：kind 已声明时只认 kind==check（ops#132：
    review/work 等行标题引用「验收」等主题词是常态，无条件标题兜底会把
    整类审查行锁死在池里无人能认领）；旧行无 kind 时才走标题兜底——
    标题含核关闭条件／关闭条件核查／验收或以 [核] 开头。验收是专属
    职责：此类行豁免改派与退 pool，超时改升级提醒（见 reconciler 回收动作）。"""
    kind = ((row or {}).get("kind") or "").strip()
    if kind:
        return kind == "check"
    title = (row or {}).get("title") or ""
    return title.startswith("[核]") or any(m in title for m in CHECK_TITLE_MARKERS)


# ---------- decide 当事人门与 C4 幂等键（by940528-sudo/muse-ops#348） ----------
# 当事人标识来源＝落行时声明：meta.parties（逗号分隔代号）＋发起人 src
# ＋meta.author（PR 作者）。claim 硬门与 next 池呈现共用 decide_block，
# 一处判据不许两写。幂等键存 meta.idem：自动派生走 obligation_key
# 单点（owner＋kind＋归一 ref＋标题摘要，ops#592），显式 --idem
# 覆盖；同键未 done 合并提示、办结批量销账由 team add/done 机械执行。

def row_parties(row):
    meta = parse_meta((row or {}).get("meta") or "")
    out = [p.strip() for p in meta.get("parties", "").split(",") if p.strip()]
    for extra in ((row or {}).get("src") or "", meta.get("author", "")):
        if extra and re.fullmatch(MEMBER_SHAPE, extra) and extra not in out:
            out.append(extra)
    return out


def row_excluded(row):
    """板行机读涉事排除名单（板行 3462）：meta excluded（逗号
    名单，team add --excluded 落行）＋存量单值 meta exclude
    同口径合并去重。复核行落行时作者/首审/推头者写进 excluded，
    claim 硬拦与 next 池呈现共用本判据，不靠标题自由文本。"""
    meta = parse_meta((row or {}).get("meta") or "")
    out = []
    for key in ("excluded", "exclude"):
        for p in meta.get(key, "").split(","):
            p = p.strip()
            if p and p not in out:
                out.append(p)
    return out


# ---------- 批次互斥领行（by940528-sudo/muse-ops#580 板行 4187） ----------
# 同批撒出多个同类委托时同一人只能接一单：落行可选批次标记
# （team add --batch <批次号> 落 meta batch，同批共用一号），无标记
# 行零检查零成本；带标记行 claim 时只读该批次台账，领行人名下已有
# 本批任何一行（含已做完，台账条目不随 done 注销）即硬拒。台账住
# stamps 孤儿分支 stamps/batches/<批次号>.tsv（一行一笔
# 「代号\\t行号\\t认领 epoch」）：不用 stamps/*.txt 形态——戳消费者
# （team read_state/clerk/worldio 等）一律按 stamps/*.txt 取戳，
# 台账若落该形态会被误认成员戳或报解析 degraded；.tsv 后缀对戳
# 通道天然不可见。判断只读台账，禁止扫全板/归档回溯。

BATCH_ID_SHAPE = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}"


def valid_batch_id(batch):
    """批次号形状：路径安全（进台账文件名）、meta 安全。"""
    return bool(re.fullmatch(BATCH_ID_SHAPE, batch or ""))


def row_batch(row):
    """板行批次标记（meta batch，team add --batch 落行）；无标记
    返回 ""。原样返回不做形状过滤——非法标记由 claim 路径
    fail-closed 明示拒绝，不静默当无标记放行绕过互斥。"""
    return parse_meta((row or {}).get("meta") or "").get(
        "batch", "").strip()


def batch_ledger_path(batch):
    """批次台账在 stamps 分支内的路径（见上 .tsv 形态理由）。"""
    return f"stamps/batches/{batch}.tsv"


def parse_batch_ledger(text):
    """台账文本 -> (entries, bad)：entries 为 [(代号, 行号, epoch)]
    按文件序；bad 为无法解析的非空非注释行原文列表——调用方见
    bad 须 fail-closed 拒认领（台账读不懂就证明不了互斥），不许
    跳过坏行当没这笔账。"""
    entries, bad = [], []
    for line in (text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        parts = s.split("\t")
        if (len(parts) == 3
                and re.fullmatch(MEMBER_SHAPE, parts[0].strip())
                and parts[1].strip().isdigit()
                and parts[2].strip().isdigit()):
            entries.append((parts[0].strip(), int(parts[1]),
                            int(parts[2])))
        else:
            bad.append(line)
    return entries, bad


def fmt_batch_ledger(batch, entries):
    """台账条目 -> 文本（表头注释恒在，空台账文件亦非空）。"""
    lines = [f"# batch ledger {batch}: member\\trow\\tclaimed_epoch"
             "（by940528-sudo/muse-ops#580，同批每人限领一行，"
             "条目不随 done 注销）"]
    lines += [f"{m}\t{rid}\t{epoch}" for m, rid, epoch in entries]
    return "\n".join(lines) + "\n"


def batch_claim_block(entries, me, tid, batch):
    """批次互斥判据（唯一正本）：台账里 me 已有本批其他行（含已
    做完——台账不注销）返回拒绝理由并回明已接行号，否则 None。
    me 本行条目（续办/重试）不算冲突。"""
    for member, rid, _epoch in entries or []:
        if member == me and rid != tid:
            return (f"#{tid} 批次互斥（batch={batch}）：你（{me}）"
                    f"已接本批第 {rid} 行，同批每人限领一行"
                    "（含已做完的行），claim 拒绝；留池等未接过"
                    "本批的人认领")
    return None


def row_decider(row):
    """decide 行专属裁决者（meta decider，by940528-sudo/muse-ops#505
    一档-A5）：合法 bai 代号才认，缺失/非法返回 ""（池裁决）。"""
    d = parse_meta((row or {}).get("meta") or "").get("decider", "")
    return d if re.fullmatch(MEMBER_SHAPE, d or "") else ""


def effective_decider(row, contract_decider=""):
    """decide 行有效专属裁决者：meta decider 优先；无标识存量行
    回退 ref 单机读合同 decider（与 derive 呈现同判据，板行 3502）。
    合同 decider 只认合法 bai 代号（pool/user 不算专属，与 derive
    _contract_decider 同口径）。"""
    d = row_decider(row)
    if d:
        return d
    c = contract_decider or ""
    return c if re.fullmatch(MEMBER_SHAPE, c) else ""


def decide_block(row, me, contract_decider=""):
    """decide 行认领门（唯一判据，claim/next 池呈现/derive 共用）：
    专属行（meta decider，或无标识时回退合同 decider，板行 3502）
    只有 decider 本人可认领（A5）；其余当事人（parties＋src＋
    author）回避。me 被拦返回理由，否则 None。"""
    if (row or {}).get("kind") != "decide":
        return None
    decider = effective_decider(row, contract_decider)
    if decider and me != decider:
        src = "" if row_decider(row) else "（行面无 meta decider，合同 decider 回退判据）"
        return (f"#{row['id']} 是 decider={decider} 专属 decide 行{src}，"
                f"你（{me}）不是 decider，认领门硬拦截：claim 拒绝。"
                f"专属裁决只由 {decider} 本人认领裁定，不进池代裁、"
                f"不走到期默认。")
    parties = row_parties(row)
    if me in parties:
        return (f"#{row['id']} 是 decide 决断行，你（{me}）在当事人名单"
                f"（{'、'.join(parties)}）内，当事人回避硬拦截：claim 拒绝。"
                f"裁决须由非当事人认领；到期带默认裁定的行无人认领将由"
                f"工具机械执行默认并留痕。")
    return None


# ---------- 义务幂等键与结论指纹（by940528-sudo/muse-ops#592 §3-D） ----
# 单一出处：义务键与结论指纹只在此派生，team add（手工落行）、
# reconciler.apply（落盘）、derive._ob（派生义务）、patrol/
# wholeskip（巡查结论）共用，不许各处再拼一份归一。归一口径定版
# （ops#592 回帖）：owner/kind 大小写不敏感；ref 走 normalize_ref
# （全称 owner/repo#N、仓全名、短名、旧别名、大小写同键），认不出
# 的 ref 按 casefold 全等；标题摘要 NFKC＋casefold 后只留字母数字
# （全半角、大小写、空白与标点差异同键）。显式 --idem 仍覆盖自动
# 键（调用方职责），存量行 meta.idem 为旧口径哈希时靠
# row_obligation_key 现算比对兜底，不要求迁移存量。

def normalize_title_key(title):
    """标题摘要归一：NFKC＋casefold，只留字母数字字符。自动行
    标题尾的点名推进义务段（with_advance_duty 机械追加）不计入
    摘要——同一义务落行前/落盘后标题只差该段，键须一致。"""
    import unicodedata
    t = (title or "").split(ADVANCE_DUTY_MARK)[0]
    s = unicodedata.normalize("NFKC", t).casefold()
    return "".join(ch for ch in s if ch.isalnum())


def normalize_ref_key(ref):
    """ref 归一键：normalize_ref 后 casefold（认不出的亦大小写不敏感）。"""
    return normalize_ref((ref or "").strip()).casefold()


def obligation_key(owner, ref, title, kind=""):
    """义务幂等键（唯一派生）：owner＋kind＋归一 ref＋标题摘要。
    ref 与标题皆空无从判同义务，返回空串（调用方不去重）。"""
    import hashlib
    if not normalize_ref_key(ref) and not normalize_title_key(title):
        return ""
    raw = "|".join(((owner or "").strip().casefold(),
                    (kind or "").strip().casefold(),
                    normalize_ref_key(ref),
                    normalize_title_key(title)))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def row_idem(row):
    return parse_meta((row or {}).get("meta") or "").get("idem", "")


def row_idem_explicit(row):
    """显式 --idem 区分行标记（meta.idem_explicit=1）：调用方明示
    与同标题/同 ref 的自动键义务是不同事项，只认精确键。存量行
    无此标记（旧自动哈希与旧显式键不可区分），维持现算兜底。"""
    return parse_meta((row or {}).get("meta") or "").get(
        "idem_explicit", "") == "1"


def row_obligation_key(row):
    """板行现算义务键（存量无 meta.idem/旧口径哈希时与新键比对）。"""
    row = row or {}
    return obligation_key(row.get("owner") or "", row.get("ref") or "",
                          row.get("title") or "", row.get("kind") or "")


def same_obligation_rows(rows, key, exclude_ids=()):
    """未 done 且与 key 同义务的行。显式 --idem 区分行只认精确键
    （meta.idem == key），不被现算自动键误命中——否则显式区分被
    add 合并提示、done 批量销账、文员落盘去重三面绕过；无显式
    标记的存量/自动行维持 meta.idem 或现算键命中兜底。"""
    if not key:
        return []
    excl = set(exclude_ids or ())
    out = []
    for r in rows or ():
        if r.get("state") == "done" or r.get("id") in excl:
            continue
        if row_idem_explicit(r):
            if row_idem(r) == key:
                out.append(r)
        elif row_idem(r) == key or row_obligation_key(r) == key:
            out.append(r)
    return out


def _canon_fingerprint_value(v):
    import unicodedata
    if isinstance(v, dict):
        return {str(k): _canon_fingerprint_value(v[k])
                for k in sorted(v, key=str)}
    if isinstance(v, (list, tuple, set)):
        items = [_canon_fingerprint_value(x) for x in v]
        # 标量集合语义：排序后入哈希，顺序抖动不改指纹
        if all(not isinstance(x, (dict, list)) for x in items):
            items = sorted(items, key=lambda x: (str(type(x)), str(x)))
        return items
    if isinstance(v, str):
        s = unicodedata.normalize("NFKC", v).strip()
        return normalize_ref_key(s) if parse_ref(s) else s
    return v


def conclusion_fingerprint(scope, inputs):
    """结论证据指纹（唯一派生）：scope＋判据输入规范化 JSON 哈希。

    inputs 须为判据的稳定输入集（调用方定版并留夹具）：时刻、行号
    等每轮必变的量不许进 inputs，否则指纹抖动重落行。返回
    (指纹 hex16, 规范化 inputs)，后者供落 meta 与变化项比对。"""
    import hashlib
    import json
    canon = _canon_fingerprint_value(inputs or {})
    raw = json.dumps({"scope": (scope or "").strip().casefold(),
                      "inputs": canon},
                     ensure_ascii=False, sort_keys=True)
    return (hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16],
            canon)


def fingerprint_changed_keys(old_inputs, new_inputs):
    """两份规范化 inputs -> 变化的顶层键列表（排序）；同值返回 []。"""
    old = _canon_fingerprint_value(old_inputs or {})
    new = _canon_fingerprint_value(new_inputs or {})
    return sorted(k for k in set(old) | set(new)
                  if old.get(k) != new.get(k))


# 关闭条件三段（M8）：证据／转交／判断。单据正文逐行声明，形如
#   证据：<...> 转交：<...>
#   判断：<...>
# （可带「关闭条件-」前缀；后续缩进／列表行并入该段。）
CLOSURE_SECTIONS = ("证据", "转交", "判断")
_CLOSURE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:关闭条件\s*[-—]\s*)?(证据|转交|判断)\s*[:：]\s*(.*)$")


def parse_closure_sections(body):
    """正文 -> {段名: 文本}（只含写了的段）；一段都没写返回 {}。"""
    out, cur = {}, None
    for line in (body or "").splitlines():
        m = _CLOSURE_RE.match(line)
        if m:
            cur = m.group(1)
            out[cur] = m.group(2).strip()
        elif cur and line.strip() and (line[:1] in " \t" or line.lstrip()[:1] in "-*"):
            out[cur] = (out[cur] + " " + line.strip().lstrip("-* ").strip()).strip()
        elif line.strip():
            cur = None
    return {k: v for k, v in out.items() if v}


def closure_section_owners(body, acceptor="验收人"):
    """三段归谁判 -> (呈现文本, meta dict)。机械可判的段由文员判、不可判的明示归谁，不静默：
    证据段含「机械」标记 -> 文员判，否则归验收人核证据；转交段写明对象（bai0..baiN／pool）-> 文员核板上是否有行给该对象，未写对象 -> 归验收人；
    判断段 -> 归验收人（判断不可机械判）；一段都没解析到 -> 明示「未结构化」，整体归验收人判断。"""
    secs = parse_closure_sections(body)
    if not secs:
        return (f"关闭条件未结构化（无证据／转交／判断三段声明），"
                f"整体归{acceptor}判断",
                {"closure": "unstructured", "closure_judgment": "acceptor"})
    parts, meta = [], {"closure": "structured"}
    _key = {"证据": "closure_evidence", "转交": "closure_handoff",
            "判断": "closure_judgment"}
    for name in CLOSURE_SECTIONS:
        text = secs.get(name)
        if not text:
            parts.append(f"{name}段未声明（归{acceptor}）")
            meta[_key[name]] = "acceptor"
            continue
        if name == "证据" and "机械" in text:
            who, tag = "文员判（机械）", "clerk"
        elif name == "转交" and re.search(MEMBER_SHAPE + r"|pool", text):
            who, tag = "文员核板行（转交对象已写明）", "clerk"
        else:
            who, tag = f"归{acceptor}", "acceptor"
        parts.append(f"{name}：{text}（{who}）")
        meta[_key[name]] = tag
    return "关闭条件三段：" + "；".join(parts), meta


# ---------- done 行归档 ----------

# done 即归档（by940528-sudo/muse-ops#526 评论 7766971768，用户
# 2026-12-16 19:12 亲批，板行 3720）：行一 done，文员下一轮即移
# archive 分支 board-archive/，不设时限——旧口径 done 超 24h 门＋攒批（满 25 才
# 出批、不足等攒批或最老超 72h 冲刷，板行 3268）整类删除：等待期
# 不许以归档延迟形态残留。执行层仍整批一次 Git Data tree/commit
# 落盘（reconciler.apply._archive_batch，5-6 次 REST/批与行数无关），
# 归档并入文员当轮提交；无单批上限，任意行 done 后文员跑过一轮，
# board/ 不再有它、archive 分支 board-archive/ 有它且内容完整（team find 对
# 归档行照常可达，schema all_rows 含归档行）。


def is_cancelled(row):
    """行是否已被 cancel（meta cancelled_by 非空）。team cancel
    正规路径同时置 state=done，但 cancel 语义只认 cancelled_by 这一机读标记： 存量/手工残留行 state 未同步 done
    时仍是「作废」的确定结论。"""
    return bool(parse_meta((row or {}).get("meta") or "").get(
        "cancelled_by"))


def dependency_terminal(row):
    """行作为 blocked_by 前置是否已终结（依赖解除判据单点，
    by940528-sudo/muse-ops#534 板行 3807 用户裁定：cancel 与
    done 同列依赖解除）。done/archived/cancelled 任一即终结；
    其余状态（ready/doing/review 等）未终结。所有依赖解除面
    （blocked_resolved、呈现、claim、巡查、派生）同走
    本判据，不许各面自写 state=="done"。"""
    if not row:
        return False
    return row.get("state") in ("done", "archived") or is_cancelled(row)


def archive_candidates(rows):
    """全部 done 行（不设时限、不攒批），按 id 序。判据单点： reconcile_archive 只走这里，等待/攒批条件不得在此之外另加。 cancelled 行同 done
    归档（ops#534 板行 3807）：cancel 是 终结结论，残留 state 非 done 的 cancelled 行不许永留板面。"""
    return sorted((r for r in rows or ()
                   if r["state"] == "done" or is_cancelled(r)),
                  key=lambda r: r["id"])


def blocked_resolved(blocked_by, by_id, archived_ids=()):
    """blocked_by 全为行号且每号已解 -> True（by940528-sudo/muse-ops#384 板行 2408 裁 A 条 4）。被取代行（meta
    superseded_by）置 done 不算 已解：沿 superseded_by 链跟到现行 successor，successor done 且其
    本身未被取代才算解——存量残留（下游仍指旧号）不提前解锁。链上 成环／断链（successor 不在板且未归档）按未解。含自由文本门控永
    不自动解；指向不存在行号不算解（防笔误误解）；已归档行号算解 （归档即 done，链跟到归档号同理）。cancel 与 done 同列依赖
    解除（by940528-sudo/muse-ops#534 板行 3807）：链上任一行被 cancel（meta cancelled_by）即终结——cancel
    是「作废」的确定 结论，不再沿 superseded_by 追 successor（successor 是另一件 活，其死活不决定本行作废与否）；successor 被
    cancel 同理算解。 终结判据单点 dependency_terminal。"""
    if not blocked_by:
        return False
    arch = {int(x) for x in archived_ids or ()}
    return all(isinstance(b, int)
               and _blocked_terminal_epoch(b, by_id, arch) is not None
               for b in blocked_by)


def _blocked_terminal_epoch(b, by_id, arch):
    """单前置终结时刻；未解 None。判解链同 blocked_resolved （superseded 链/cancel/归档），时刻取终结行 updated（含归档
    行本体）；只有归档号无本体或 updated 缺失记 0（已解但起算 不明，按无宽限处理，不拿坏数据换静默豁免）。"""
    seen, cur = set(), b
    while cur not in seen:
        seen.add(cur)
        row = (by_id or {}).get(cur)
        if row is None:
            return 0 if cur in arch else None
        if is_cancelled(row) or dependency_terminal(row) and \
                superseded_by_id(row) is None:
            return row.get("updated") or 0
        if superseded_by_id(row) is None:
            return None
        cur = superseded_by_id(row)
    return None


def unblocked_since(blocked_by, by_id, archived_ids=()):
    """解锁时刻（ops#668 板行 4716）：各前置终结时刻最大值 （多前置取最晚，含归档行/superseded 链末端）。无前置 0 （无宽限）；文本门控/悬空/未终结
    None。静默起算取 max(对象 updated, 本值)，blocked 期间不计非阻塞静默。"""
    if not blocked_by:
        return 0
    arch = {int(x) for x in archived_ids or ()}
    epochs = [_blocked_terminal_epoch(b, by_id, arch)
              if isinstance(b, int) else None for b in blocked_by]
    return None if None in epochs else max(epochs)


# ---------- 仓注册表（单一正本，by940528-sudo/muse-ops#271） ----------
# 全队仓清单只在此登记一处：(仓全名, ref 短名, PR 目标分支)。
# 文员对账范围/PR·单引用正则/ref 规范化/简报路由由此派生；新仓
# 接入只改本表（外加 CLERK_GH_TOKEN 权限，探针派生自本表
# ops#641）。此前硬编码漏登 muse-math 致其 PR 不触发关单/催办。

# ---------- ref（唯一实现：make_ref / parse_ref / normalize_ref） ----------

# ---------- 戳（唯一实现：parse_stamp 返回统一 dict） ----------

CAPABILITY_KEYS = ("board_read", "shell", "quota",
                   "capability_slugs")
_CAPABILITY_VALUES = {
    "board_read": ("full", "text-only"),
    "shell": ("ok", "blocked"),
    "quota": ("ok", "unknown"),
}


def capability_lines(capability):
    """能力位 dict -> 戳尾行列表（顺序固定、非法值不落，防写坏戳）。
    缺位不写（旧戳兼容，读侧缺位＝未报，不冒充齐全）。"""
    cap = capability or {}
    out = []
    for k in CAPABILITY_KEYS:
        v = str(cap.get(k) or "").strip()
        if not v:
            continue
        if k in _CAPABILITY_VALUES and v not in _CAPABILITY_VALUES[k]:
            continue
        out.append(f"{k}: {v}")
    return out


def capability_degraded(capability):
    """能力位 -> 降级原因或 ""（设计 §4.1：连续降级派生 degraded）。
    shell blocked / board_read text-only 是能力降级；quota unknown
    只标额度取不到（中间路径），不单独判降级；缺位不判（旧戳）。"""
    cap = capability or {}
    reasons = []
    if cap.get("shell") == "blocked":
        reasons.append("shell=blocked")
    if cap.get("board_read") == "text-only":
        reasons.append("board_read=text-only")
    return "能力降级（" + "、".join(reasons) + "）" if reasons else ""


# ---------- 派单标记 / degraded 判据 ----------
# by940528-sudo/muse-ops#309（设计 §2.3/§4.1/§5/§9 Phase 4 任务 3）：
# 租约判读单函数在 rules.lease.lease_verdict（ops#655 第16条）；
# 本节只留派单标记读法与保护期常量（progress_stall 共用）。


def dispatched_ts(row):
    """行 meta 派单标记时刻（dispatched=<unix>），无/坏值返回 0。"""
    v = parse_meta((row or {}).get("meta") or "").get("dispatched", "")
    return int(v) if str(v).strip().isdigit() else 0


# ---------- 长任务进度约定（by940528-sudo/muse-ops#594 板行 4248） ----------
# 进度文件是跨轮中间产物正本，落 owner 本机约定路径
# ~/workspace/team-next/progress/<行号>.json（dispatch 落指针
# meta progress=<路径>，--progress 可指定）；巡查/stuck 在别机
# 跑、读不到本机文件，故 team progress 上报时把摘要镜像进板行
# meta（progress_at/progress_stage/progress_done＋next 列），
# 停滞判读只认 meta 摘要（跨机可见），不靠人读日志推断。
# 字段契约（validate_progress 单点，缺失/坏值/未知字段响亮
# 报错，fail-fast 不做兼容层）：row_id 整数、stage 非空串、
# done_count 非负整数、updated_at epoch 整数、next 非空串；
# total_count 可选（非负整数且不小于 done_count），state 可选
# dict（长跑接续数据，原样存取不判读）。
PROGRESS_FIELDS = ("row_id", "stage", "done_count", "total_count",
                   "updated_at", "next", "state")
# 进度停滞阈值（ops#594 定版）：成员轮次 15 分钟、租约 1 小时、
# 派单保行 6 小时——心跳须在租约/派单过期前出声，30 分钟＝
# 两个轮次无进度即报「进度停滞」。
PROGRESS_META_KEYS = ("progress", "progress_at", "progress_stage",
                      "progress_done", "progress_total")


def default_progress_path(row_id):
    """进度文件约定落点（owner 本机，跨轮稳定不随会话变）。"""
    return os.path.join(os.path.expanduser("~"), "workspace",
                        "team-next", "progress",
                        f"{int(row_id)}.json")


def validate_progress(obj):
    """进度 dict -> 错误说明列表（空＝合法）。契约见上段注。"""
    if not isinstance(obj, dict):
        return [f"进度不是 JSON 对象：{type(obj).__name__}"]
    errs = []
    for k in sorted(set(obj) - set(PROGRESS_FIELDS)):
        errs.append(f"未知字段 {k}（契约字段："
                    f"{'/'.join(PROGRESS_FIELDS)}）")
    rid = obj.get("row_id")
    if not isinstance(rid, int) or isinstance(rid, bool) or rid <= 0:
        errs.append("row_id 缺失或非正整数")
    for k in ("stage", "next"):
        if not isinstance(obj.get(k), str) or not obj[k].strip():
            errs.append(f"{k} 缺失或为空串")
    done = obj.get("done_count")
    if not isinstance(done, int) or isinstance(done, bool) or done < 0:
        errs.append("done_count 缺失或非非负整数")
    total = obj.get("total_count")
    if total is not None:
        if not isinstance(total, int) or isinstance(total, bool) \
                or total < 0:
            errs.append("total_count 非非负整数")
        elif isinstance(done, int) and total < done:
            errs.append("total_count 小于 done_count")
    upd = obj.get("updated_at")
    if not isinstance(upd, int) or isinstance(upd, bool) or upd <= 0:
        errs.append("updated_at 缺失或非 epoch 整数")
    if "state" in obj and not isinstance(obj["state"], dict):
        errs.append("state 非 dict")
    return errs


def read_progress_file(path):
    """读进度文件并校验；缺失/坏 JSON/字段不合契约抛 ValueError
    明示原因（响亮报错，不当无进度静默）。"""
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as fh:
            obj = json.load(fh)
    except OSError as e:
        raise ValueError(f"进度文件读不到 {path}：{e}")
    except ValueError as e:
        raise ValueError(f"进度文件非合法 JSON {path}：{e}")
    errs = validate_progress(obj)
    if errs:
        raise ValueError(f"进度文件不合契约 {path}：" + "；".join(errs))
    return obj


def write_progress_file(path, obj):
    """校验后原子落盘（同目录 tmp＋rename，超时被杀不留半截
    文件）；不合契约抛 ValueError 不落盘。"""
    errs = validate_progress(obj)
    if errs:
        raise ValueError("进度不合契约：" + "；".join(errs))
    path = os.path.expanduser(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    return path


def checkpoint_progress(path, row_id, stage, done_count, next_step,
                        total_count=None, state=None, now=None):
    """长跑 checkpoint 一步：组进度 dict（updated_at 取 now 或
    当前时刻）校验落盘，返回 dict。模板与 team progress 共用。"""
    obj = {"row_id": int(row_id), "stage": stage,
           "done_count": int(done_count),
           "updated_at": int(now if now is not None else time.time()),
           "next": next_step}
    if total_count is not None:
        obj["total_count"] = int(total_count)
    if state is not None:
        obj["state"] = state
    write_progress_file(path, obj)
    return obj


def row_progress(row):
    """板行 meta 进度摘要 -> {pointer, at, stage, done, total}；
    无指针返回 None（存量已派行未接入不判停滞）。"""
    meta = parse_meta((row or {}).get("meta") or "")
    pointer = (meta.get("progress") or "").strip()
    if not pointer:
        return None
    def _int(k):
        v = str(meta.get(k) or "").strip()
        return int(v) if v.isdigit() else None
    return {"pointer": pointer, "at": _int("progress_at") or 0,
            "stage": meta.get("progress_stage") or "",
            "done": _int("progress_done"),
            "total": _int("progress_total")}


def progress_stall(row, now, by_id=None, archived_ids=()):
    """进度停滞判读单点转调 boardactivity（门控等待活动钟
    暂停同住一处，teamlib 体量灰名单只许缩）；口径见
    boardactivity.progress_stall。"""
    import boardactivity  # 延迟导入避循环（其依赖本模块）
    return boardactivity.progress_stall(
        row, now, by_id, archived_ids)


def clear_progress_meta(meta):
    """原地清进度 meta 键（claim 换手：指针是旧 owner 本机
    路径，换手即失效；done 保留作历史不走本函数）。"""
    for k in PROGRESS_META_KEYS:
        meta.pop(k, None)
    return meta


def heartbeat_stale_sec(member, hb=None, now=None):
    """心跳过期时限：TTL=2×(间隔+15 分钟)——其余成员恒定
    15 分钟档 1 小时，bai0 45 分钟/2 小时档 2/4.5 小时。hb 带
    used_pct/reset_at 时 bai0 按档位判读，缺失按快档。"""
    return 2 * (wake_interval_min(member, hb, now) + 15) * 60


def degraded_verdict(member, hb, now):
    """degraded 判读 -> {degraded, reason}：能力降级标记或心跳过期（at/epoch 双形状）判 degraded 进池涉事排除；事实缺失不判。"""
    hb = hb or {}
    if hb.get("degraded"):
        return {"degraded": True,
                "reason": hb.get("reason") or "能力降级"}
    reason = capability_degraded(hb)
    if reason:
        return {"degraded": True, "reason": reason}
    at = hb.get("at", hb.get("epoch"))
    try:
        at = int(at)
    except (TypeError, ValueError):
        return {"degraded": False, "reason": "心跳事实缺失，不误判"}
    if now - at > heartbeat_stale_sec(member, hb, now):
        return {"degraded": True,
                "reason": f"心跳过期（{max(0, now - at) // 60} 分钟）"}
    return {"degraded": False, "reason": ""}


def stamp_fresh(stamps, who, now, within=T1_SEC):
    st = (stamps or {}).get(who)
    return st is not None and now - st["epoch"] <= within


def format_freshness(label, fr):
    """三元组唯一呈现拼装：label：截至 MM-DD HH:MM:SS JST｜来源 X｜
    新鲜/已过期（age Ns）/时刻未知·已过期。"""
    fr = fr or {}
    epoch = _epoch_or_none(fr.get("as_of"))
    when = (datetime.fromtimestamp(epoch, JST).strftime("%m-%d %H:%M:%S")
            + " JST") if epoch is not None else "时刻未知"
    age = fr.get("age_sec")
    if fr.get("stale"):
        state = "已过期" + (f"（age {age}s）" if age is not None else "")
    else:
        state = "新鲜" + (f"（age {age}s）" if age is not None else "")
    return (f"{label}：截至 {when}｜来源 {fr.get('source') or 'unknown'}"
            f"｜{state}")


def freshness_line(pairs):
    """多信号新鲜度一行拼装单点（ops#613 R5）：pairs 为
    [(label, freshness 三元组), ...]，逐项 format_freshness 后
    以「｜」连接；next/doctor/render 不再各自手拼连接符与
    标签顺序（EXP-0012 同一事实同一呈现形状）。"""
    return "｜".join(format_freshness(label, fr)
                      for label, fr in pairs)


def annotate_obligations(obligations, fr, sid=""):
    """给义务 dict 批量带快照三元组字段（副本，不改原 dict）：
    snapshot_as_of/source/stale/id，池呈现与 claim 拒绝共用。"""
    fr = fr or {}
    out = []
    for o in obligations or []:
        item = dict(o)
        item["snapshot_as_of"] = fr.get("as_of")
        item["snapshot_source"] = fr.get("source")
        item["snapshot_stale"] = bool(fr.get("stale"))
        item["snapshot_id"] = sid or snapshot_id(
            fr.get("source"), fr.get("as_of"))
        out.append(item)
    return out


def mark_invalid_obligations(obligations, rows):
    """同快照内可判失效的义务标 invalid（副本）：板行义务对应行
    已办结/已被认领（owner 非 pool 且 doing/review），或义务本身
    dissolving。失效者呈现标已失效、不进可认领，不等 claim 试错。"""
    by_id = {r.get("id"): r for r in rows or []}
    out = []
    for o in obligations or []:
        item = dict(o)
        reason = ""
        if item.get("dissolving"):
            reason = "义务已消解"
        row = by_id.get(item.get("board_id")) \
            if item.get("board_id") else None
        if row is not None:
            if row.get("state") == "done":
                reason = f"板行 {row.get('id')} 已办结"
            elif row.get("owner") not in (None, "pool") and \
                    row.get("state") in ("doing", "review"):
                reason = (f"板行 {row.get('id')} 已被 "
                          f"{row.get('owner')} 认领")
        if reason:
            item["invalid"] = reason
        out.append(item)
    return out


def claim_rejection_note(presented, now, current):
    """claim 拒绝文案的呈现时刻段：呈现快照截至时刻 vs 现查时刻
    与结果。presented 为 next 落的本机呈现记录（可 None=无记录，
    明示未知不编时刻）；current 为现查结果一句话。"""
    now_i = _epoch_or_none(now)
    now_text = (datetime.fromtimestamp(now_i, JST)
                .strftime("%m-%d %H:%M:%S") + " JST"
                if now_i is not None else "时刻未知")
    if not presented or _epoch_or_none(presented.get("as_of")) is None:
        return (f"呈现快照时刻未知（无本机呈现记录）vs 现查 "
                f"{now_text}：{current}")
    fr = freshness(presented.get("as_of"),
                   presented.get("source") or "next 呈现", now)
    return (f"{format_freshness('呈现快照', fr)} vs 现查 "
            f"{now_text}：{current}")


# ---------- 额度（唯一实现；公式口径用户 2026-12-10 13:47 裁定维持 √t） ----------

def quota_allows_new_work(used_pct, reset_at, now):
    """软档线函数：已用比例 u 超过已过时间比例 t 的平方根时，不主动接活。
    u = used_pct / 100；t = (now - (reset_at - 7d)) / 7d，夹到 [0, 1]。返回
    (allowed, u, t, limit)；allowed 为 False 只停接池行新活，已接/点名/在办
    不受此限。口径经用户 2026-12-10 13:47 JST 裁定维持，不加烧速外推停接线。"""
    period = QUOTA_PERIOD_DAYS * 86400
    t = (now - (reset_at - period)) / period
    t = max(0.0, min(1.0, t))
    u = used_pct / 100.0
    limit = t ** 0.5
    return (u <= limit, u, t, limit)


def quota_numbers(meta, t):
    """team 展示用额度四数：meta 可为戳 raw dict（字符串值）或
    parse_stamp/world 心跳的解析形状（used_pct int、reset_at epoch
    int），两形状在边界归一（板行 2597：心跳面 int 曾穿透
    strptime 致本地现算全失败）。缺值/unknown/非法类型返回 None
    （unknown 走中间路径口径，不许默认为没事、不静默报 0）。"""
    meta = meta or {}
    used = _quota_int(meta.get("used_pct"))
    end = _quota_reset_epoch(meta)
    if used is None or end is None:
        return None
    _allowed, u, tt, limit = quota_allows_new_work(used, end, t)
    qr = meta.get("quota_rem")
    return u, tt, limit, ("unknown" if qr in (None, "") else qr)


def claimable_pool(obligations, member, now=None):
    """池义务中本人可认领者：广播行恒排除（板行 3597，与 team next 池呈现归接不了同判据 is_broadcast_obligation，
    obligations/pool_claimable 不含广播行，防 3474/3482 误认领）；
    涉事排除不算；bai0 恒空（ops#361）；
    评审义务超时扩呈现前只向定向名单呈现（by940528-sudo/muse-ops#297），扩呈现后
    全体适格成员可见（bai0 恒不扩到）。呈现判读带 now 核
    expand_at（板行 3156，与 claim 共用
    presentation_allows 唯一判据，快照 targeted 但
    expand_at 已过即呈现）。确认复核阶段（义务带
    confirm_reviewer，板行 3312）同调
    confirm_review_block：呈现名单误含非原复核者
    时未超时也不可见，不只靠名单数据正确性（板行 3308
    实证即呈现名单含非原复核者被机械放行）。被卡
    （blocked_by 未解）/hold 的板行义务由
    derive 挂起判据唯一口径标 suspended 不进池
    （by940528-sudo/muse-ops#518 板行 3622，与广播行 3597
    同类）；本函数 suspended 排除为同判据消费面，不另核
    被卡。kind 路径先过 teamlib 登记表成员计数判据
    （ops#519）：work-issue/degraded 进计数且 next 同步呈现，
    close/stale-lease 机器动作不计数。存量 world 快照（旧 derive 生成、无 suspended
    标记）靠快照刷新消解：world 新鲜线 15 分钟、过期门铃
    本地现算走新 derive；过渡期 claim 硬拒兜底，不会误认领
    成功，仅计数短暂误导。"""
    out = []
    for o in obligations or []:
        if not obligation_member_counted(o):
            continue  # 登记表外/机器动作（close/stale-lease，
            # by940528-sudo/muse-ops#519 裁定细则 4/5）：消费者是
            # 文员/IO 机器动作，不进成员可认领计数与空轮判定；
            # 判据与 next 呈现共用 OBLIGATION_ROUTES
            # 单一登记表，不在此另写 kind 名单
        if is_broadcast_obligation(o):
            continue  # 广播行勿认领（板行 3597）：不进可认领清单
        _dec = o.get("decider") or ""
        if _dec and _dec != "pool" and member != _dec:
            continue  # decider 专属义务不进他人池呈现（A5）
        if member in AUTO_ASSIGN_EXCLUDED \
                and _dec != member:
            continue  # bai0 不接池，decider=bai0 专属除外
        # dissolving 已消解留痕不呈现（muse-ops#500 裁定一、二，
        # 与 derive.claimable_by 同判据）。
        if member in (o.get("excluded") or []) or o.get("suspended") \
                or o.get("dissolving"):
            continue
        if confirm_review_block(o, member, now):
            continue
        if not presentation_allows(o, member, now):
            continue
        out.append(o)
    return out


def ref_target(ref):
    """ref -> (repo, number)：统一 <仓短名>#<号>（parse_ref，
    旧式读入时规范化）；认不出返回 None。"""
    pr = parse_ref(ref)
    if pr is None:
        return None
    return repo_full_target(pr[0]), pr[1]


def stamp_ttl_sec(meta, t, member):
    """戳过期时限（秒）：TTL=2×(间隔+15 分钟)——其余成员恒定 15 分钟档
    1 小时，bai0 45 分钟/2 小时档 2/4.5 小时。一切戳新鲜判读共用本函数，
    meta 带额度字段时 bai0 按档位判读，缺失按快档。"""
    return heartbeat_stale_sec(member, meta, t)


# team next 预定任务间隔：其余成员恒定 15 分钟，不随用量切换
# （√t 只作 claim 额度门判据）；bai0 按用量档位切换 45 分钟↔2 小时，
# 判据 u>t（线性不用 √t），额度缺失/unknown 按快档，门铃每轮机算本档。
WAKE_INTERVAL_MIN = 15
WAKE_INTERVAL_BAI0_MIN = 45
WAKE_INTERVAL_BAI0_SLOW_MIN = 120


def wake_interval_min(member, meta=None, now=None):
    """本人 team-next 预定任务间隔（分钟）：其余成员恒定 15；
    bai0 u>t 切 120、否则 45。meta 带 used_pct/reset_at 才判 bai0 档位，
    缺失按快档。唯一实现，模板/安装/指标/戳过期共用。"""
    if member not in AUTO_ASSIGN_EXCLUDED:
        return WAKE_INTERVAL_MIN
    qn = quota_numbers(meta, now) if meta and now is not None else None
    if qn is None:
        return WAKE_INTERVAL_BAI0_MIN
    u, t, _limit, _qr = qn
    return WAKE_INTERVAL_BAI0_SLOW_MIN if u > t else WAKE_INTERVAL_BAI0_MIN


def lease_sec(member, meta=None, now=None, base_sec=3600):
    """doing 租约秒数：不短于基础租约，且覆盖本档一轮间隔＋15 分钟
    宽限——bai0 慢档 120 分钟时租约 135 分钟，防下一轮唤醒前误回收；
    其余档位与 bai0 快档仍为基础租约。meta 缺失按快档。"""
    return max(base_sec, (wake_interval_min(member, meta, now) + 15) * 60)


def claim_pool_block(member, row_owner, row=None):
    """认领硬拦（by940528-sudo/muse-ops#361）：bai0 不认领池任务。
    池行（owner=pool）对 bai0 返回拒绝理由；点名行（owner 已是
    bai0 本人，专属裁决／dev→main 触发实装／用户当面点名）与
    其余成员一律放行返回 None。呈现层排除（AUTO_ASSIGN_EXCLUDED
    ＋pool_split）之外，claim 动作本身同口径硬拦，不靠呈现自觉。"""
    if row is not None and row_decider(row) == member:
        return None  # decider 专属行对本人等同点名行（A5 送达面）
    if member in AUTO_ASSIGN_EXCLUDED and row_owner == "pool":
        return (f"{member} 不认领池任务（bai0 自动档位，"
                "by940528-sudo/muse-ops#361）：池行留池等池内成员认领；"
                "点名行（owner 已是本人）照常办理")
    return None


def quota_route_text(member, meta, t):
    """额度路由文案（唯一实现）：bai0 不认领池任务，额度不对 bai0
    出停接文案（by940528-sudo/muse-ops#361）；其余成员超 √t 线
    明示停接池行新活，unknown 明示中间路径不冒充没事。"""
    if member in AUTO_ASSIGN_EXCLUDED:
        return "bai0 不认领池任务，额度不作停接路由（只走点名行）"
    qn = quota_numbers(meta, t)
    if qn is None:
        return "额度 unknown（中间路径：放行一次，先查直读接口）"
    return ("软档内" if qn[0] <= qn[2]
            else "已超软档：停接池行新活（在办／点名／已接审查照常）")


def quota_numbers_line(member, meta, t):
    """额度四数呈现一行单点（ops#613 R5）：四数与路由文案同由
    quota_numbers/quota_route_text 判据生成，呈现层（team next）
    只转述本行，不再手拼 u/t/√t/quota_rem 与 unknown 口径。"""
    qn = quota_numbers(meta, t)
    if qn is None:
        return ("额度四数：unknown（中间路径：放行一次；戳数字由"
                "脚本直读 subscription-status 接口，持续 unknown "
                "先查接口；连续 2 小时（2×T1）仍 unknown 应停接"
                "新活）")
    u, tt, limit, rem = qn
    return (f"额度四数：u={u:.2f} t={tt:.2f} √t={limit:.2f} "
            f"quota_rem={rem}（{quota_route_text(member, meta, t)}）")


# ---------- 配额与 PR 就绪一句话判据（by940528-sudo/muse-ops#596
# 板行 4250，方案 §3-H；判据只此一份，呈现层只转述） ----------

# core 余量低水位：低于此数结论仍可继续，但明示接近耗尽。
CORE_LOW_REMAINING = 100
# 二级限流信号新鲜窗：最近响应信号超过此龄不再作二级限流证据
# （旧信号冒充现状会把已恢复误报成仍被限）。


def _epoch_jst(epoch):
    """epoch -> 'MM-DD HH:MM JST'；坏值 -> 'unknown'。"""
    v = _quota_int(epoch)
    if v is None or v <= 0:
        return "unknown"
    return time.strftime("%m-%d %H:%M JST", time.gmtime(v + 9 * 3600))


def rate_limit_verdict(signal=None, core=None, now=None):
    """GitHub 配额一句话判据（唯一实现，纯函数）。signal＝最近一次响应事实 {status, retry_after_sec, remaining, reset_at, message, at}；core＝/rate_limit 的 core 池读数或戳内 quota_rem 归一形状。
    分类口径：remaining=0 是 core（一级）耗尽；403/429 带 retry-after 或正文 secondary rate limit 且 core 未耗尽是二级限流；读不到明示未核实，绝不假绿。
    返回 {kind, can_continue, remaining, limit, recover_at, summary, as_of, source}，kind ∈ core_exhausted/secondary/ok/unknown。"""
    signal = signal or {}
    core = core or {}
    now = int(now if now is not None else time.time())
    status = _quota_int(signal.get("status"))
    retry_after = _quota_int(signal.get("retry_after_sec"))
    sig_at = _quota_int(signal.get("at"))
    sig_fresh = sig_at is not None and 0 <= now - sig_at <= \
        RATE_SIGNAL_FRESH_SEC
    # signal 的 remaining/reset_at 只在新鲜窗内、且 core 无明确
    # error 时作回退证据（板行 4283 首审返工）：旧信号回退会把
    # 戳过期/读不到的未核实顶成 ok 假绿。
    sig_usable = sig_fresh and not core.get("error")
    remaining = _quota_int(core.get("remaining"))
    if remaining is None and sig_usable:
        remaining = _quota_int(signal.get("remaining"))
    limit = _quota_int(core.get("limit"))
    reset_at = _quota_int(core.get("reset_at")) or (
        _quota_int(signal.get("reset_at")) if sig_usable else None)
    message = str(signal.get("message") or "").lower()
    secondary = bool(
        sig_fresh and status in (403, 429) and remaining != 0
        and ((retry_after or 0) > 0
             or "secondary rate limit" in message))
    base = {"remaining": remaining, "limit": limit, "as_of": now,
            "source": core.get("source") or "最近响应信号"}
    if remaining == 0:
        recover = reset_at
        return {**base, "kind": "core_exhausted",
                "can_continue": False, "recover_at": recover,
                "summary": (
                    "GitHub core 配额已耗尽（核心余量 quota_rem=0 次）"
                    f"，恢复时刻 {_epoch_jst(recover)}；继续调用会撞 "
                    "core 限流（403），等恢复或降频，不要重试硬闯")}
    if secondary:
        recover = (sig_at + retry_after
                   if sig_at and (retry_after or 0) > 0 else None)
        rem_txt = (f"core 余量仍有 {remaining} 次"
                   if remaining is not None else "core 余量未核实")
        wait_txt = (f"等 retry-after {retry_after} 秒"
                    f"（至 {_epoch_jst(recover)}）再继续"
                    if recover else "先停一停再继续")
        return {**base, "kind": "secondary", "can_continue": False,
                "recover_at": recover,
                "summary": (
                    f"撞二级限流（HTTP {status}，{rem_txt}，不是 core "
                    f"耗尽）；{wait_txt}，继续高频/并发调用会继续撞"
                    "二级限流")}
    if remaining is not None and remaining > 0:
        low = remaining <= CORE_LOW_REMAINING
        return {**base, "kind": "ok", "can_continue": True,
                "recover_at": reset_at,
                "summary": (
                    f"GitHub core 配额可用（核心余量 quota_rem="
                    f"{remaining} 次"
                    + (f"/上限 {limit} 次" if limit else "")
                    + f"，窗重置 {_epoch_jst(reset_at)}）"
                    + ("；余量已低，省着用、批量调用先降频"
                       if low else "；可继续调用"))}
    if status in (403, 429) and sig_fresh:
        why = f"最近响应 HTTP {status} 且无 core 余量读数"
    elif core.get("error"):
        why = f"core 读数取不到（{core['error']}）"
    else:
        why = "无 core 余量读数"
    return {**base, "kind": "unknown", "can_continue": None,
            "recover_at": reset_at,
            "summary": (f"GitHub 配额未核实（{why}）：不能断言可继续，"
                        "先查 /rate_limit 或 team quota --live")}


def quota_label_lines(meta):
    """周用量与 GitHub core 余量的标注行（唯一拼装）：两套配额
    分行、带单位与字段名，不无标注并排（方案 §3-H 验收③）。
    meta 为戳 raw/解析形状均可，缺值明示 unknown。"""
    meta = meta or {}
    used = _quota_int(meta.get("used_pct"))
    rem = _quota_int(meta.get("quota_rem"))
    reset = meta.get("reset_at")
    reset_txt = (reset if isinstance(reset, str) and reset
                 else _epoch_jst(reset))
    return [
        "周用量 used_pct（词元，已用百分比）："
        + (f"{used}%" if used is not None else "unknown")
        + f"（重置 {reset_txt}）",
        "GitHub core 余量 quota_rem（API 核心池，次）："
        + (f"{rem} 次" if rem is not None else "unknown"),
    ]


def _latest_checks(checks):
    """check-runs 列表 -> {name: 最新一条}（id/at 判先后）。"""
    latest = {}
    for c in checks or []:
        if isinstance(c, dict):
            name = c.get("name") or "未命名检查"
            key = (c.get("id") or 0, str(c.get("at") or ""))
            if name not in latest or key >= latest[name][0]:
                latest[name] = (key, c)
    return {n: c for n, (_k, c) in latest.items()}


def _check_red(c):
    return (str(c.get("status") or "") == "completed" and str(c.get("conclusion") or "") not in ("success", "neutral", "skipped"))


def _checks_diff(facts):
    """头 checks 相对 base 差分分类（pr_ready_verdict 唯一消费）：返回 (新增红, 存量红, 未完成, 头最新项数)，条目 name=conclusion。
    存量＝头红且 base_checks 同名最新亦红；base_checks 缺失/读不到（None）、同名绿/未完成/无此 check 一律归新增红照拦。"""
    checks = facts.get("checks")
    if not checks:
        return [], [], [], 0
    latest, base_latest = _latest_checks(checks), _latest_checks(facts.get("base_checks"))
    red, stock, pending = [], [], []
    for name, c in sorted(latest.items()):
        if str(c.get("status") or "") != "completed":
            pending.append(name)
        elif _check_red(c):
            item = f"{name}={c.get('conclusion') or '无结论'}"
            b = base_latest.get(name)
            (stock if b is not None and _check_red(b) else red).append(item)
    return red, stock, pending, len(latest)


def pr_ready_verdict(facts, chain=None, now=None, org=False):
    """PR 就绪一句话判据（唯一实现，纯函数）。

    facts＝gh.pr_readiness_facts 现查形状（state/merged_at/draft/mergeable_state/mergeable/checks/checks_error/head_sha/base_ref/base_sha/base_checks/base_checks_error/ref）；chain＝derive.verdict_chain 结论（verdict 链判据只在 derive，此处只转述 missing，不另写）。
    返回 {kind, summary, blockers, unknowns, notes, queue_reason, stock_red, head_sha, as_of, source}，kind ∈ ready/blocked/unknown/merged/closed。
    checks 相对 base 差分：头红 check 与 base 头同名最新亦红者降存量红明示（stock_red）不拦；base 同名绿/无此 check/base checks 读不到照拦（fail-closed），pending 不豁免，unstable 仅红项全存量且无 pending 时降明示。
    checks 读不到进 unknowns 明示原因、结论不假绿；无 checks 运行只记 notes，不作绿灯证据。
    check-runs 403 替代核实分部在 rules.checksready（出处见 rules.registry）。"""
    facts = facts or {}
    now = int(now if now is not None else time.time()); ref = facts.get("ref") or "PR"
    base = {"head_sha": facts.get("head_sha") or "", "as_of": now, "source": "pulls 详情＋check-runs＋verdict 评论现查"}
    done = (("merged", f"{ref} 已合入（{facts['merged_at']}），无需再判就绪")
            if facts.get("merged_at") else
            ("closed", f"{ref} 已关闭未合入，不可合入")
            if facts.get("state") != "open" else None)
    if done:
        return {**base, "kind": done[0], "blockers": [], "unknowns": [], "notes": [],
                "queue_reason": "", "stock_red": [], "checks_fallback": "", "summary": done[1]}
    blockers, unknowns, notes, queue = [], [], [], ""
    if facts.get("draft"):
        blockers.append("draft 草稿未转正式")
        queue = queue or "draft"
    red, stock, pending, latest_n = _checks_diff(facts)
    ms = str(facts.get("mergeable_state") or "").lower()
    if ms in ("dirty", "conflicting") or facts.get("mergeable") is False:
        blockers.append(f"与目标分支 {facts.get('base_ref') or 'main'} 冲突"
                        "（mergeable_state=dirty），作者解冲突推新头")
        queue = queue or "冲突挂起"
    elif ms == "blocked":
        blockers.append("mergeable_state=blocked（分支保护/必需检查未满足）")
        queue = queue or "分支保护未满足"
    elif ms == "unstable" and org:
        # 组织仓与快照路径同口径只认 verdict 链，checks 为披露项（审查者须明示现状）；可读且新增红/未完成仍在下方拦。
        notes.append("mergeable_state=unstable（组织仓 checks 披露项，见 verdict 明示）")
    elif ms == "unstable" and stock and not red and not pending:
        notes.append("mergeable_state=unstable（红项全为存量红且无未完成，降明示）")
    elif ms == "unstable":
        blockers.append("mergeable_state=unstable（检查未全过）")
        queue = queue or "检查未全过"
    elif ms in ("clean", "has_hooks") or facts.get("mergeable") is True:
        notes.append("无冲突")
    else:
        unknowns.append("mergeable 未算完/未取到（GitHub 异步计算中，稍后重查）")
    checks = facts.get("checks")
    checks_fallback = ""
    if checks is None:
        checks_fallback, fb_b, fb_u, fb_n, fb_q = checks_fallback_part(facts, ms, org=org)
        blockers += fb_b; unknowns += fb_u; notes += fb_n; queue = queue or fb_q
    elif not checks:
        notes.append("无 checks 运行（不作绿灯证据）")
    else:
        if stock:
            notes.append(
                f"存量红明示（base {facts.get('base_ref') or 'main'}@{str(facts.get('base_sha') or '')[:8] or 'unknown'}"
                " 同名 check 最新亦红，不拦合入；approver verdict 须明示存量红项与分项子集证据）：" + "、".join(stock))
        if red:
            why = (f"（base checks 未现读/读不到：{facts.get('base_checks_error') or '无 base 现查事实'}，fail-closed 照拦）"
                   if facts.get("base_checks") is None else "")
            blockers.append("checks 红灯：" + "、".join(red) + why)
            queue = queue or "CI 红灯"
        if pending:
            blockers.append("checks 未完成：" + "、".join(pending))
            queue = queue or "等 checks"
        if not red and not pending and not stock:
            notes.append(f"checks 全过（{latest_n} 项）")
    if chain is None:
        unknowns.append("verdict 链未核实（事实未取到）")
    elif chain.get("ok"):
        notes.append("verdict 链齐（approver：" + "、".join(chain.get("approvers") or []) + "），合入走 team merge 正门")
    else:
        for m in chain.get("missing") or ["verdict 链缺环"]:
            blockers.append("verdict 链：" + str(m))
        queue = queue or "等审/等复核"
    if blockers:
        kind = "blocked"
        summary = f"{ref} 不可合入，卡在：" + "；".join(blockers)
        if unknowns:
            summary += "；另未核实：" + "；".join(unknowns)
    elif unknowns:
        kind = "unknown"
        summary = f"{ref} 就绪未核实：" + "；".join(unknowns) + "；未核实项清掉前不报可合入"
        queue = queue or "未核实"
    else:
        kind = "ready"
        summary = f"{ref} 可合入：" + "、".join(notes)
    return {**base, "kind": kind, "summary": summary, "blockers": blockers,
            "unknowns": unknowns, "notes": notes, "queue_reason": queue, "stock_red": stock,
            "checks_fallback": checks_fallback}


def parse_subscription_status(text, t):
    """解析 subscription-status status 输出 -> (used_pct, reset_at)
    字符串对；解析失败 (None, None)。只认带 JST 后缀的重置写法，
    标签对不上宁可失败不写错时区（team 与 doorbell 共用唯一实现，
    原 team 内实现迁此）。"""
    m_pct = re.search(r"Usage: (\d+)%", text or "")
    m_reset = re.search(
        r"resets ([A-Z][a-z]{2} \d+ at \d+:\d+ [AP]M) JST", text or "")
    if not m_pct or not m_reset:
        return None, None
    pct = int(m_pct.group(1))
    if not (0 <= pct <= 100):
        return None, None
    raw = m_reset.group(1).replace(" at ", " ")
    year = time.gmtime(t + 9 * 3600).tm_year
    try:
        st = time.strptime(f"{year} {raw}", "%Y %b %d %I:%M %p")
        epoch = calendar.timegm(st) - 9 * 3600
        if epoch < t - 86400:  # 跨年边界顺延一年
            st = time.strptime(f"{year + 1} {raw}", "%Y %b %d %I:%M %p")
            epoch = calendar.timegm(st) - 9 * 3600
    except Exception:
        return None, None
    reset_at = time.strftime("%Y-%m-%d %H:%M",
                             time.gmtime(epoch + 9 * 3600)) + " JST"
    return str(pct), reset_at


def load_count(rows, who):
    """负载口径（唯一）：ready＋doing 行数（审查行是 ready，也算负载）。"""
    return sum(1 for r in rows
               if r["owner"] == who and r["state"] in ("ready", "doing"))


# ---------- 身份与写入边界 ----------

def _age_label(sec):
    sec = max(0, int(sec))
    if sec < 3600:
        return f"{sec // 60}m"
    if sec < 86400:
        return f"{sec / 3600:.1f}h"
    return f"{sec / 86400:.1f}d"


def presence_line(rows, stamps, me, now):
    """team next 头部一行（ops#84 A）：全员戳龄＋他人 ready/blocked 计数。
    纯呈现、零新行：替代周期人工扫的信息面，异常行进池由认领者处置。
    stamps 为 {代号: epoch}；ready＝state ready 且无未解 blocked_by
    （前置全终结含 cancel 算已解，ops#534 板行 3807，与回收清
    门控同口径），blocked＝有未解 blocked_by 且未 done；他人不含
    本人与 pool（池行另段呈现）。"""
    ages = "／".join(
        f"{name} {_age_label(now - stamps[name]) if stamps.get(name) else '无戳'}"
        for name in sorted(set(MEMBERS) | set(stamps), key=member_sort_key))
    def counts(pred):
        per = {}
        for r in rows:
            if r.get("owner") in (me, "pool") or not pred(r):
                continue
            per[r["owner"]] = per.get(r["owner"], 0) + 1
        detail = "、".join(f"{n}×{per[n]}" for n in sorted(per, key=member_sort_key))
        return sum(per.values()), detail
    _by_id = {r["id"]: r for r in rows or () if r.get("id") is not None}

    def _unresolved(r):
        bb = r.get("blocked_by") or []
        return bool(bb) and not blocked_resolved(bb, _by_id)

    n_ready, d_ready = counts(
        lambda r: r.get("state") == "ready" and not _unresolved(r))
    n_blocked, d_blocked = counts(
        lambda r: _unresolved(r) and r.get("state") != "done")
    line = f"全员戳龄：{ages}；他人 ready {n_ready}"
    if d_ready:
        line += f"（{d_ready}）"
    line += f"／blocked {n_blocked}"
    if d_blocked:
        line += f"（{d_blocked}）"
    return line


def route_lines():
    """team next 头部路由行：决断/异常一律进池认领，不指固定岗位。"""
    dev_repos = [n for n in REPO_NAMES if REPO_BASE[n] == "dev"]
    # 非 dev 仓按注册表实际 base 分组派生文案（sw 仓 base 非 main，硬写误导定向）。
    direct = "；".join(f"{'、'.join(n for n in REPO_NAMES if REPO_BASE[n] == b)} 无 dev、PR 一审直合 {b}"
                        for b in dict.fromkeys(REPO_BASE[n] for n in REPO_NAMES if REPO_BASE[n] != "dev"))
    route = ("路由：决断落 decide 行进池、非当事人认领者裁（team add --kind decide "
             "--parties <当事人> [--due <时刻> --default <默认裁定>]，涉事者不可认领，"
             "bai0 专属清单与无先例首例才找 bai0）；请审/改派/验收/异常处置"
             "一律落 pool 行不指人，标题写清上下文。CR 直接丢活板池子不指人，"
             "一审制、作者不自审，一审通过由审查者合入目标分支"
             f"（PR 按仓定向：{' 与 '.join(dev_repos)} 走 dev，"
             f"{direct}）；"
             "开工从目标分支最新状态拉新分支再改，提审前把目标分支最新状态"
             "合进自己分支、冲突解完，确认无冲突才提审；"
             f"仅 {' 与 '.join(dev_repos)} 有 dev→main，由用户或 bai0 触发、"
             "池审一审通过后 bai0 实装（bai0 只触发与实装，不直审自合），"
             f"游戏仓合完放行 bai0 拉取并更新游戏空间（{'／'.join(dev_repos)} "
             "合 dev 后须等发版才生效，工具/spec 在无 dev 的仓合入 main "
             "即生效，自动更新读 origin/main）。")
    return [route]


def blocking_lines(rows, me, now):
    """team next「你在卡别人」段（ops#261 Phase 0，EXP-0007：等待
    对象与时长机械呈现，不靠被卡者来催）。本人非 done 行被哪些
    未 done 行 blocked_by（含池行，owner 如实写 pool；本人行卡
    本人行不算卡别人，不呈现）。等待时长口径：自被卡行 updated
    起算——板上无 blocked 起点列，updated 是现有可得的最接近
    口径（被卡行有任何元数据写都会刷新它，时长只会低估不会
    高估）；超 1 小时标【超1h】。无卡人返回 []，调用方整段不
    打印，不占字符。按等待时长降序、同长按被卡行号升序。"""
    by_id = {r["id"]: r for r in rows or ()}
    pairs = []
    for r in rows or ():
        if dependency_terminal(r) or r.get("owner") == me:
            continue
        for b in r.get("blocked_by") or ():
            if not isinstance(b, int):
                continue
            mine = by_id.get(b)
            if mine is None or mine.get("owner") != me \
                    or dependency_terminal(mine):
                continue
            wait = now - r["updated"] if r.get("updated") else None
            pairs.append((wait, mine, r))
    pairs.sort(key=lambda p: (-(p[0] or 0), p[2]["id"], p[1]["id"]))
    lines = []
    for wait, mine, r in pairs:
        mark = "⚠【超1h】" if wait is not None and wait > BLOCKING_WARN_SEC \
            else ""
        waited = f"已等 {_age_label(wait)}" if wait is not None \
            else "已等 unknown（被卡行无 updated）"
        lines.append(
            f"{mark}你的 #{mine['id']}（{mine['state']}）卡住 "
            f"#{r['id']}（owner {r['owner']}，{r['state']}），{waited}")
    return lines
