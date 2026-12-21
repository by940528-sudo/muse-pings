#!/usr/bin/env python3
"""rules.registry — 规则注册表：每条规则的 id/参数/来源/说明。

出处只写在本表（since 字段），代码注释与 docstring 不再写
单号/板行号；存量注释出处由 gates 注释出处门灰名单钉住、
只许缩不许增，缩到零后灰名单删行。事故复盘写 docs/incidents/，
不写进函数。

覆盖口径（机械可枚举，测试同口径复算，漏登记即红）：
- criterion：判据单点清单登记的每个判据函数；
- threshold：生产模块顶层阈值常量（后缀 _SEC/_DAYS/_MIN/
  _HOURS/_TTL/_LIMIT/_CAP/_THRESHOLD/_AFTER/_AGE/_STREAK/
  _REMAINING/_SAMPLE 及裸名 THRESHOLD；纪元/版本/状态码/
  分页数不是规则阈值，不登记），params 值须与常量实测值
  一致，改阈值同批改本表；
- route：义务路由表每个义务类别，params 须与路由表一致。

字段：id 唯一；kind 三类之一；params 参数 dict（无参数为空
dict）；since 来源单号，形如 ops 加井号加数字，登记时未逐条
溯源者记「未考」——溯源后改写，不得猜填；note 一句说明；
impl 实现位置「相对路径:符号」。

新增规则先登记本表再落实现；改规则＝改本表参数＋加用例，
禁止在已有函数里加特例分支绕过登记。
"""

REGISTRY = [
    {'id': 'criterion:obligation_key', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '义务幂等键', 'impl': 'teamlib.py:obligation_key'},
    {'id': 'criterion:same_obligation_rows', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '义务去重', 'impl': 'teamlib.py:same_obligation_rows'},
    {'id': 'criterion:second_review_obligation', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '第二审选义务', 'impl': 'derive.py:second_review_obligation'},
    {'id': 'criterion:close_rule', 'kind': 'criterion', 'params': {}, 'since': 'ops#639', 'note': '关单单函数（待关判据/work 阻断/PR 维度同源）', 'impl': 'rules/close.py:close_rule'},
    {'id': 'criterion:review_excluded', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '评审涉事排除名单', 'impl': 'derive.py:review_excluded'},
    {'id': 'criterion:merge_row_excluded', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '派生 excluded 并入行 meta 名单', 'impl': 'derive.py:merge_row_excluded'},
    {'id': 'criterion:direct_merge_exempt', 'kind': 'criterion', 'params': {}, 'since': 'ops#807', 'note': 'bai0 直落合入机读豁免标记判读：PR 正文（作者 bai0）或 merge commit 的 merge-exempt 行，类型/依据指针/merger/head 合式才豁免对账决断', 'impl': 'rules/mergeboard.py:direct_merge_exempt'},
    {'id': 'criterion:merge_board_gate', 'kind': 'criterion', 'params': {}, 'since': 'ops#798', 'note': 'team merge 板行/登记面派生门：待复核未终局拦截、维护人型须登记维护人合入，不认 big 自报', 'impl': 'rules/mergeboard.py:merge_board_gate'},
    {'id': 'criterion:presentation_allows', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '定向呈现范围', 'impl': 'teamlib.py:presentation_allows'},
    {'id': 'criterion:confirm_review_block', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '确认复核身份约束', 'impl': 'teamlib.py:confirm_review_block'},
    {'id': 'criterion:claimable_pool', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '池可认领判据（R6 归位）', 'impl': 'teamlib.py:claimable_pool'},
    {'id': 'criterion:world_inbox_full', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '收件箱判读面（R6 下沉）', 'impl': 'inbox.py:world_inbox_full'},
    {'id': 'criterion:build_world', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': 'world 纯判读核心（R6 下沉）', 'impl': 'inbox.py:build_world'},
    {'id': 'criterion:parse_contract', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '合同机读头解析（R6 下沉）', 'impl': 'inbox.py:parse_contract'},
    {'id': 'criterion:row_excluded', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '板行机读排除名单读法', 'impl': 'teamlib.py:row_excluded'},
    {'id': 'criterion:lease_verdict', 'kind': 'criterion', 'params': {}, 'since': 'ops#655', 'note': '板行租约/fencing', 'impl': 'rules/lease.py:lease_verdict'},
    {'id': 'criterion:is_review_row', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '行同种检测：审查行', 'impl': 'teamlib.py:is_review_row'},
    {'id': 'criterion:is_silence_row', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '行同种检测：静默行', 'impl': 'teamlib.py:is_silence_row'},
    {'id': 'criterion:is_b_proposal_row', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '行同种检测：B 级提议行', 'impl': 'teamlib.py:is_b_proposal_row'},
    {'id': 'criterion:is_norow_check_row', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': '行同种检测：无板行检出行', 'impl': 'teamlib.py:is_norow_check_row'},
    {'id': 'criterion:human_done_entries_from_meta', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': 'human 落痕解析', 'impl': 'teamlib.py:human_done_entries_from_meta'},
    {'id': 'criterion:clean_body', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'clean_body', 'impl': 'schema.py:clean_body'},
    {'id': 'criterion:find_command', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'find_command', 'impl': 'schema.py:find_command'},
    {'id': 'criterion:parse_verdict', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_verdict', 'impl': 'schema.py:parse_verdict'},
    {'id': 'criterion:parse_rework_done', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_rework_done', 'impl': 'schema.py:parse_rework_done'},
    {'id': 'criterion:parse_suspended_review', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_suspended_review', 'impl': 'schema.py:parse_suspended_review'},
    {'id': 'criterion:suspended_review_signal', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': 'suspended_review_signal', 'impl': 'rules/reviewhold.py:suspended_review_signal'},
    {'id': 'criterion:parse_machine_line', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_machine_line', 'impl': 'schema.py:parse_machine_line'},
    {'id': 'criterion:parse_signer', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_signer', 'impl': 'schema.py:parse_signer'},
    {'id': 'criterion:parse_block_line', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_block_line', 'impl': 'schema.py:parse_block_line'},
    {'id': 'criterion:cross_ref_lint', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'cross_ref_lint', 'impl': 'schema.py:cross_ref_lint'},
    {'id': 'criterion:parse_done_human', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_done_human', 'impl': 'rules/scans.py:parse_done_human'},
    {'id': 'criterion:done_human_authorized', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'done_human_authorized', 'impl': 'rules/scans.py:done_human_authorized'},
    {'id': 'criterion:parse_acceptor_name', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'parse_acceptor_name', 'impl': 'rules/scans.py:parse_acceptor_name'},
    {'id': 'criterion:src_issue_number', 'kind': 'criterion', 'params': {}, 'since': 'ops#612', 'note': 'src_issue_number', 'impl': 'rules/scans.py:src_issue_number'},
    {'id': 'criterion:stuck_findings', 'kind': 'criterion', 'params': {}, 'since': 'ops#613', 'note': 'stuck_findings', 'impl': 'teamgraph.py:stuck_findings'},
    {'id': 'criterion:substantive_activity_at', 'kind': 'criterion', 'params': {}, 'since': 'ops#650', 'note': '实质板面活动判据；created_at 入候选 ops#499 板行 5112（实证 ops#661 板行 5111）', 'impl': 'boardactivity.py:substantive_activity_at'},
    {'id': 'criterion:gate_resume_at', 'kind': 'criterion', 'params': {}, 'since': 'ops#685', 'note': '门控等待活动钟暂停与解锁恢复时刻（板行 5288 裁定）：blocked_by 未解期 progress/dispatch/lease 检出与租约回收暂停，解锁自 gate_resume_at 恢复', 'impl': 'boardactivity.py:gate_resume_at'},
    {'id': 'criterion:expected_wait', 'kind': 'criterion', 'params': {}, 'since': 'ops#715', 'note': '裁定背书预期等待双件判据（板行 5542）：expected_wait_until＋evidence 双齐不依赖 hold，未到期抑制活动检出/回收、到期 expected_wait_expired 落 pool decide', 'impl': 'boardactivity.py:expected_wait'},
    {'id': 'criterion:personal_owner', 'kind': 'criterion', 'params': {}, 'since': 'ops#704', 'note': '个人机绑定行判据（板行 5511）：meta personal_owner=baiN 只许绑定人本人认领，回收/改派豁免、误改派 ready 行机械回绑定人，bai0 永不入改派候选', 'impl': 'teamlib.py:personal_owner'},
    {'id': 'criterion:chain_active', 'kind': 'criterion', 'params': {}, 'since': 'ops#203', 'note': '同 ref 自派链推进判据：自派链在推进时 ready 行只 nudge 不改派/不退 pool', 'impl': 'reconciler/hygiene.py:chain_active'},
    {'id': 'criterion:board_findings', 'kind': 'criterion', 'params': {}, 'since': 'ops#613', 'note': 'board_findings', 'impl': 'teamgraph.py:board_findings'},
    {'id': 'criterion:load_assignable', 'kind': 'criterion', 'params': {}, 'since': 'ops#613', 'note': 'load_assignable', 'impl': 'teamgraph.py:load_assignable'},
    {'id': 'criterion:freshness_line', 'kind': 'criterion', 'params': {}, 'since': 'ops#613', 'note': 'freshness_line', 'impl': 'teamlib.py:freshness_line'},
    {'id': 'criterion:quota_numbers_line', 'kind': 'criterion', 'params': {}, 'since': 'ops#613', 'note': 'quota_numbers_line', 'impl': 'teamlib.py:quota_numbers_line'},
    {'id': 'criterion:ops_linked_numbers', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': 'ops_linked_numbers', 'impl': 'gh/source.py:ops_linked_numbers'},
    {'id': 'criterion:close_when_pr_refs', 'kind': 'criterion', 'params': {}, 'since': '未考', 'note': 'close_when_pr_refs', 'impl': 'gh/source.py:close_when_pr_refs'},
    {'id': 'criterion:guard_command', 'kind': 'criterion', 'params': {}, 'since': 'ops#657', 'note': '命令评论/CLI 共用 guard 判读', 'impl': 'rules/command.py:guard_command'},
    {'id': 'criterion:command_from_comment', 'kind': 'criterion', 'params': {}, 'since': 'ops#657', 'note': '命令评论入口归一', 'impl': 'rules/command.py:command_from_comment'},
    {'id': 'criterion:command_from_cli', 'kind': 'criterion', 'params': {}, 'since': 'ops#657', 'note': '命令 CLI 入口归一', 'impl': 'rules/command.py:command_from_cli'},
    {'id': 'threshold:schema.py:FAST_TIMEOUT_SEC', 'kind': 'threshold', 'params': {'FAST_TIMEOUT_SEC': 120}, 'since': '未考', 'note': 'FAST_TIMEOUT_SEC 阈值单点于 schema.py', 'impl': 'schema.py:FAST_TIMEOUT_SEC'},
    {'id': 'threshold:clerk/bookkeep.py:ROUND_LIMIT', 'kind': 'threshold', 'params': {'ROUND_LIMIT': 3}, 'since': '未考', 'note': 'ROUND_LIMIT 阈值单点于 clerk/bookkeep.py', 'impl': 'clerk/bookkeep.py:ROUND_LIMIT'},
    {'id': 'threshold:gh/xrepo.py:MERGED_WINDOW_SEC', 'kind': 'threshold', 'params': {'MERGED_WINDOW_SEC': 604800}, 'since': '未考', 'note': 'MERGED_WINDOW_SEC 阈值单点于 gh/xrepo.py', 'impl': 'gh/xrepo.py:MERGED_WINDOW_SEC'},
    {'id': 'threshold:doorbell.py:WORLD_REFRESH_RETRY_SEC', 'kind': 'threshold', 'params': {'WORLD_REFRESH_RETRY_SEC': 300}, 'since': '未考', 'note': 'WORLD_REFRESH_RETRY_SEC 阈值单点于 doorbell.py', 'impl': 'doorbell.py:WORLD_REFRESH_RETRY_SEC'},
    {'id': 'threshold:doorbell.py:WORLD_REFRESH_STALE_SEC', 'kind': 'threshold', 'params': {'WORLD_REFRESH_STALE_SEC': 300}, 'since': 'ops#498', 'note': 'WORLD_REFRESH_STALE_SEC 阈值单点于 doorbell.py', 'impl': 'doorbell.py:WORLD_REFRESH_STALE_SEC'},
    {'id': 'threshold:schema.py:WORLD_FRESH_SEC', 'kind': 'threshold', 'params': {'WORLD_FRESH_SEC': 900}, 'since': 'ops#589', 'note': '新鲜度三元组与同快照判定            每个对外信号（门铃判定/next 呈现/板面快照/spec BRIEF 版本/克隆同步/配额/world 快照）呈现时带「截至时刻/来源/是否过期」三元组，同一 生成函数产出、同一格式化函数呈现，各处不手拼时刻文案（EXP 0012）', 'impl': 'schema.py:WORLD_FRESH_SEC'},
    {'id': 'threshold:flags.py:MAX_EXPIRY_DAYS', 'kind': 'threshold', 'params': {'MAX_EXPIRY_DAYS': 14}, 'since': '未考', 'note': 'MAX_EXPIRY_DAYS 阈值单点于 flags.py', 'impl': 'flags.py:MAX_EXPIRY_DAYS'},
    {'id': 'threshold:flags.py:COMPAT_ACTIVE_WITHIN_SEC', 'kind': 'threshold', 'params': {'COMPAT_ACTIVE_WITHIN_SEC': 7200}, 'since': 'ops#662', 'note': '兼容逼删活跃戳上限（2 小时）', 'impl': 'flags.py:COMPAT_ACTIVE_WITHIN_SEC'},
    {'id': 'threshold:gates/mech_gates.py:FILE_LIMIT', 'kind': 'threshold', 'params': {'FILE_LIMIT': 1000}, 'since': '未考', 'note': 'FILE_LIMIT 阈值单点于 gates/mech_gates.py', 'impl': 'gates/mech_gates.py:FILE_LIMIT'},
    {'id': 'threshold:gates/mech_gates.py:FUNC_LIMIT', 'kind': 'threshold', 'params': {'FUNC_LIMIT': 120}, 'since': '未考', 'note': 'FUNC_LIMIT 阈值单点于 gates/mech_gates.py', 'impl': 'gates/mech_gates.py:FUNC_LIMIT'},
    {'id': 'threshold:inbox.py:LATENCY_SAMPLE_CAP', 'kind': 'threshold', 'params': {'LATENCY_SAMPLE_CAP': 500}, 'since': '未考', 'note': 'LATENCY_SAMPLE_CAP 阈值单点于 inbox.py', 'impl': 'inbox.py:LATENCY_SAMPLE_CAP'},
    {'id': 'threshold:rules/close.py:REJECT_RATE_LIMIT', 'kind': 'threshold', 'params': {'REJECT_RATE_LIMIT': 0.3}, 'since': '未考', 'note': 'REJECT_RATE_LIMIT 阈值单点于 rules/close.py', 'impl': 'rules/close.py:REJECT_RATE_LIMIT'},
    {'id': 'threshold:rules/policy.py:LEASE_PUSH_RENEW_SEC', 'kind': 'threshold', 'params': {'LEASE_PUSH_RENEW_SEC': 3600}, 'since': '未考', 'note': 'LEASE_PUSH_RENEW_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:LEASE_PUSH_RENEW_SEC'},
    {'id': 'threshold:rules/policy.py:SCAN_CYCLE_SEC', 'kind': 'threshold', 'params': {'SCAN_CYCLE_SEC': 1800}, 'since': '未考', 'note': 'SCAN_CYCLE_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:SCAN_CYCLE_SEC'},
    {'id': 'threshold:rules/predicates.py:SILENCE_GRACE_MIN', 'kind': 'threshold', 'params': {'SILENCE_GRACE_MIN': 15}, 'since': '未考', 'note': 'SILENCE_GRACE_MIN 阈值单点于 rules/predicates.py', 'impl': 'rules/predicates.py:SILENCE_GRACE_MIN'},
    {'id': 'threshold:rules/policy.py:SLASH_SCAN_WINDOW_SEC', 'kind': 'threshold', 'params': {'SLASH_SCAN_WINDOW_SEC': 10800}, 'since': '未考', 'note': 'SLASH_SCAN_WINDOW_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:SLASH_SCAN_WINDOW_SEC'},
    {'id': 'threshold:rules/policy.py:T1_SEC', 'kind': 'threshold', 'params': {'T1_SEC': 3600}, 'since': '未考', 'note': 'T1_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:T1_SEC'},
    {'id': 'threshold:rules/policy.py:TRANSFER_TTL_SEC', 'kind': 'threshold', 'params': {'TRANSFER_TTL_SEC': 172800}, 'since': '未考', 'note': 'TRANSFER_TTL_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:TRANSFER_TTL_SEC'},
    {'id': 'threshold:rules/policy.py:ORIGIN_CHECK_GRACE_SEC', 'kind': 'threshold', 'params': {'ORIGIN_CHECK_GRACE_SEC': 1800}, 'since': '未考', 'note': 'ORIGIN_CHECK_GRACE_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:ORIGIN_CHECK_GRACE_SEC'},
    {'id': 'threshold:rules/policy.py:BLOCKER_IDLE_SEC', 'kind': 'threshold', 'params': {'BLOCKER_IDLE_SEC': 3600}, 'since': 'ops#261', 'note': 'BLOCKER_IDLE_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:BLOCKER_IDLE_SEC'},
    {'id': 'threshold:rules/policy.py:DISPATCH_CAP_SEC', 'kind': 'threshold', 'params': {'DISPATCH_CAP_SEC': 21600}, 'since': 'ops#121', 'note': 'DISPATCH_CAP_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:DISPATCH_CAP_SEC'},
    {'id': 'threshold:rules/policy.py:PATROL_COOLDOWN_SEC', 'kind': 'threshold', 'params': {'PATROL_COOLDOWN_SEC': 5400}, 'since': '未考', 'note': '巡查检查行人工 done 后冷却窗（与 stale_entity 同口径）：处置 不更新对象状态，无冷却则检查行一 done 下一巡查即叠新行； done 后静默再满窗仍未消解则再报（新一段）。patrol 自动收尾 （meta.patrol_closed）不启动冷却', 'impl': 'rules/policy.py:PATROL_COOLDOWN_SEC'},
    {'id': 'threshold:rules/policy.py:READY_UNCLAIMED_SEC', 'kind': 'threshold', 'params': {'READY_UNCLAIMED_SEC': 14400}, 'since': '未考', 'note': 'READY_UNCLAIMED_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:READY_UNCLAIMED_SEC'},
    {'id': 'threshold:rules/policy.py:BLOCKING_WARN_SEC', 'kind': 'threshold', 'params': {'BLOCKING_WARN_SEC': 3600}, 'since': 'ops#261', 'note': 'BLOCKING_WARN_SEC 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:BLOCKING_WARN_SEC'},
    {'id': 'threshold:rules/policy.py:DISPATCH_PROTECT_SEC', 'kind': 'threshold', 'params': {'DISPATCH_PROTECT_SEC': 21600}, 'since': 'ops#309', 'note': '派单标记 / degraded 判据            ： 租约判读单函数在 rules.lease.lease_verdict； 本节只留派单标记读法与保护期常量（progress_stall 共用）', 'impl': 'rules/policy.py:DISPATCH_PROTECT_SEC'},
    {'id': 'threshold:rules/policy.py:PROGRESS_STALL_SEC', 'kind': 'threshold', 'params': {'PROGRESS_STALL_SEC': 1800}, 'since': 'ops#594', 'note': '进度停滞阈值：成员轮次 15 分钟、租约 1 小时、 派单保行 6 小时——心跳须在租约/派单过期前出声，30 分钟＝ 两个轮次无进度即报「进度停滞」', 'impl': 'rules/policy.py:PROGRESS_STALL_SEC'},
    {'id': 'threshold:rules/policy.py:QUOTA_PERIOD_DAYS', 'kind': 'threshold', 'params': {'QUOTA_PERIOD_DAYS': 7}, 'since': '未考', 'note': 'QUOTA_PERIOD_DAYS 阈值单点于 rules/policy.py', 'impl': 'rules/policy.py:QUOTA_PERIOD_DAYS'},
    {'id': 'threshold:rules/policy.py:RATE_SIGNAL_FRESH_SEC', 'kind': 'threshold', 'params': {'RATE_SIGNAL_FRESH_SEC': 600}, 'since': '未考', 'note': '二级限流信号新鲜窗：最近响应信号超过此龄不再作二级限流证据 （旧信号冒充现状会把已恢复误报成仍被限）', 'impl': 'rules/policy.py:RATE_SIGNAL_FRESH_SEC'},
    {'id': 'threshold:rules/policy.py:RELAY_TIMEOUT_SEC', 'kind': 'threshold', 'params': {'RELAY_TIMEOUT_SEC': 7200}, 'since': '未考', 'note': '经 bai0 送达；认领后 RELAY_TIMEOUT_SEC 内未送达自动回 pool、 原认领者排除。呈现（攒页文本）在 wakebrief，只呈现不判读； worldbuild 组装 relay.json 只带 relay 事实＋本判据产出的 delivery_obligations，不再调呈现层生成 page', 'impl': 'rules/policy.py:RELAY_TIMEOUT_SEC'},
    {'id': 'threshold:rules/policy.py:STALE_ENTITY_SEC', 'kind': 'threshold', 'params': {'STALE_ENTITY_SEC': 5400}, 'since': '未考', 'note': '单/PR 的 updated_at 超阈值即异常（teamquery stale_entity， patrol 按对象落 pool 检查行）。与行级 stale_unblocked 同值 不同对象，分开命名防改一处误伤另一处；值同引单一正本， teamquery/patrol 共用', 'impl': 'rules/policy.py:STALE_ENTITY_SEC'},
    {'id': 'threshold:rules/policy.py:STALE_THRESHOLD_SEC', 'kind': 'threshold', 'params': {'STALE_THRESHOLD_SEC': 5400}, 'since': 'ops#615', 'note': '静默检出阈值单一正本：行级 stale_unblocked、单/PR 级 stale_entity、held_only_issue、 hold 豁免上限、巡查再触发冷却全部引用本值，改阈值只改这一处；显示文案走 stale_threshold_label，不另写死小时数', 'impl': 'rules/policy.py:STALE_THRESHOLD_SEC'},
    {'id': 'threshold:rules/policy.py:STALE_UNBLOCKED_SEC', 'kind': 'threshold', 'params': {'STALE_UNBLOCKED_SEC': 5400}, 'since': '未考', 'note': '无前置阻塞行静默上限（用户 2026 12 13 23:45 JST 亲令定 3 小时、后改 2 小时、R7 改 1.5 小时）：ready 且无未满足前置、 updated 超阈值未动即异常（teamgraph stale_unblocked）', 'impl': 'rules/policy.py:STALE_UNBLOCKED_SEC'},
    {'id': 'threshold:teamlib.py:WAKE_INTERVAL_BAI0_MIN', 'kind': 'threshold', 'params': {'WAKE_INTERVAL_BAI0_MIN': 45}, 'since': '未考', 'note': 'WAKE_INTERVAL_BAI0_MIN 阈值单点于 teamlib.py', 'impl': 'teamlib.py:WAKE_INTERVAL_BAI0_MIN'},
    {'id': 'threshold:teamlib.py:WAKE_INTERVAL_MIN', 'kind': 'threshold', 'params': {'WAKE_INTERVAL_MIN': 15}, 'since': 'ops#310', 'note': 'team next 预定任务间隔（板行 裁定，： 只按身份定版、安装时一次设入 schedule，不再按 √t 机算自切； √t 保留为引擎路由/claim 额度门（quota_numbers/pool_split/ claim_quota_gate/derive 评审适格），不兼任降频', 'impl': 'teamlib.py:WAKE_INTERVAL_MIN'},
    {'id': 'threshold:wholeskip.py:ARCHIVE_SCAN_MARGIN_SEC', 'kind': 'threshold', 'params': {'ARCHIVE_SCAN_MARGIN_SEC': 3600}, 'since': '未考', 'note': '归档扫描下界余量：只须看 wholeskip_last 在检出窗内的 核销行（窗外 hits 与当前检出不可能同段），下界再放宽 1h 容各机时钟差，扫描按此有界、不无界全扫归档', 'impl': 'wholeskip.py:ARCHIVE_SCAN_MARGIN_SEC'},
    {'id': 'threshold:wholeskip.py:HEADLINE_MAX_GAP_SEC', 'kind': 'threshold', 'params': {'HEADLINE_MAX_GAP_SEC': 7200}, 'since': '未考', 'note': 'HEADLINE_MAX_GAP_SEC 阈值单点于 wholeskip.py', 'impl': 'wholeskip.py:HEADLINE_MAX_GAP_SEC'},
    {'id': 'threshold:wholeskip.py:HEADLINE_MIN_DELAY_SEC', 'kind': 'threshold', 'params': {'HEADLINE_MIN_DELAY_SEC': 300}, 'since': '未考', 'note': 'HEADLINE_MIN_DELAY_SEC 阈值单点于 wholeskip.py', 'impl': 'wholeskip.py:HEADLINE_MIN_DELAY_SEC'},
    {'id': 'threshold:wholeskip.py:TOLERANCE_SEC', 'kind': 'threshold', 'params': {'TOLERANCE_SEC': 120}, 'since': '未考', 'note': 'TOLERANCE_SEC 阈值单点于 wholeskip.py', 'impl': 'wholeskip.py:TOLERANCE_SEC'},
    {'id': 'threshold:wholeskip.py:WINDOW_SEC', 'kind': 'threshold', 'params': {'WINDOW_SEC': 86400}, 'since': '未考', 'note': 'WINDOW_SEC 阈值单点于 wholeskip.py', 'impl': 'wholeskip.py:WINDOW_SEC'},
    {'id': 'threshold:worldbuild.py:FRESH_SKIP_SEC', 'kind': 'threshold', 'params': {'FRESH_SKIP_SEC': 240}, 'since': 'ops#498', 'note': 'FRESH_SKIP_SEC 阈值单点于 worldbuild.py', 'impl': 'worldbuild.py:FRESH_SKIP_SEC'},
    {'id': 'criterion:detect_loop', 'kind': 'criterion', 'params': {}, 'since': 'ops#692', 'note': '卡死循环判定（同签名轮次/未结/跨度/无实质进展四条）', 'impl': 'stuckloop.py:detect_loop'},
    {'id': 'criterion:add_loop_guard', 'kind': 'criterion', 'params': {}, 'since': 'ops#692', 'note': 'add 卡点去重门（检查行/指名行堆积拦截）', 'impl': 'stuckloop.py:add_loop_guard'},
    {'id': 'criterion:waive_eligibility', 'kind': 'criterion', 'params': {}, 'since': 'ops#692', 'note': '广播份额超时豁免门（行龄/提醒/前置代理）', 'impl': 'stuckloop.py:waive_eligibility'},
    {'id': 'criterion:stale_signature', 'kind': 'criterion', 'params': {}, 'since': 'ops#803', 'note': '久未更新机读签名（同类去重并入与复发计数代理，归因类别以 gap_category 登记为准）', 'impl': 'stuckloop.py:stale_signature'},
    {'id': 'criterion:is_attribution_row', 'kind': 'criterion', 'params': {}, 'since': 'ops#803', 'note': '久未更新归因行判读（stale 两类 src 前缀，存量检查行同回路承接）', 'impl': 'stuckloop.py:is_attribution_row'},
    {'id': 'threshold:stuckloop.py:LOOP_SPAN_SEC', 'kind': 'threshold', 'params': {'LOOP_SPAN_SEC': 7200}, 'since': 'ops#692', 'note': '卡死循环跨度与无实质进展窗（2 小时）', 'impl': 'stuckloop.py:LOOP_SPAN_SEC'},
    {'id': 'threshold:stuckloop.py:WAIVE_AFTER_SEC', 'kind': 'threshold', 'params': {'WAIVE_AFTER_SEC': 10800}, 'since': 'ops#692', 'note': '广播份额超时豁免门行龄 X=3 小时（正常完成窗约 1.5 小时的 2 倍）', 'impl': 'stuckloop.py:WAIVE_AFTER_SEC'},
    {'id': 'threshold:stuckloop.py:CHECK_OPEN_LIMIT', 'kind': 'threshold', 'params': {'CHECK_OPEN_LIMIT': 2}, 'since': 'ops#692', 'note': '同 ref 未结检查行上限，达限 add 拒新检查行', 'impl': 'stuckloop.py:CHECK_OPEN_LIMIT'},
    {'id': 'threshold:stuckloop.py:OWNER_OPEN_LIMIT', 'kind': 'threshold', 'params': {'OWNER_OPEN_LIMIT': 3}, 'since': 'ops#692', 'note': '同 ref+owner 未结行上限，达限 add 拒新指名行', 'impl': 'stuckloop.py:OWNER_OPEN_LIMIT'},
    {'id': 'route:unblock', 'kind': 'route', 'params': {'rank': 0, 'pool_targets': [], 'inbox': True, 'board_carrier': True, 'machine': False}, 'since': '未考', 'note': '义务类别 unblock 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:conflict', 'kind': 'route', 'params': {'rank': 1, 'pool_targets': ['pr', 'issue'], 'inbox': True, 'board_carrier': False, 'machine': False}, 'since': '未考', 'note': '义务类别 conflict 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:rework', 'kind': 'route', 'params': {'rank': 2, 'pool_targets': ['pr'], 'inbox': True, 'board_carrier': False, 'machine': False}, 'since': '未考', 'note': '义务类别 rework 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:re-review', 'kind': 'route', 'params': {'rank': 3, 'pool_targets': ['pr'], 'inbox': True, 'board_carrier': False, 'machine': False}, 'since': '未考', 'note': '义务类别 re-review 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:review', 'kind': 'route', 'params': {'rank': 4, 'pool_targets': ['pr'], 'inbox': True, 'board_carrier': False, 'machine': False}, 'since': '未考', 'note': '义务类别 review 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:decide', 'kind': 'route', 'params': {'rank': 5, 'pool_targets': ['issue', 'board'], 'inbox': True, 'board_carrier': True, 'machine': False}, 'since': '未考', 'note': '义务类别 decide 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:work', 'kind': 'route', 'params': {'rank': 6, 'pool_targets': ['issue'], 'inbox': False, 'board_carrier': True, 'machine': False}, 'since': '未考', 'note': '义务类别 work 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:degraded', 'kind': 'route', 'params': {'rank': 7, 'pool_targets': ['issue', 'member'], 'inbox': False, 'board_carrier': False, 'machine': False}, 'since': '未考', 'note': '义务类别 degraded 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:close', 'kind': 'route', 'params': {'rank': 99, 'pool_targets': [], 'inbox': False, 'board_carrier': False, 'machine': True}, 'since': '未考', 'note': '义务类别 close 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'route:stale-lease', 'kind': 'route', 'params': {'rank': 99, 'pool_targets': [], 'inbox': False, 'board_carrier': True, 'machine': True}, 'since': '未考', 'note': '义务类别 stale-lease 的路由（优先级/进池面/收件箱/板行载体/机器执行）', 'impl': 'teamlib.py:OBLIGATION_ROUTES'},
    {'id': 'threshold:derive.py:APPEAR_STREAK', 'kind': 'threshold', 'params': {'APPEAR_STREAK': 2}, 'since': '未考', 'note': '连续出现次数阈值', 'impl': 'derive.py:APPEAR_STREAK'},
    {'id': 'threshold:derive.py:APPEAR_AGE', 'kind': 'threshold', 'params': {'APPEAR_AGE': 300}, 'since': '未考', 'note': '出现龄阈值（秒）', 'impl': 'derive.py:APPEAR_AGE'},
    {'id': 'threshold:derive.py:CONFLICT_POOL_AFTER', 'kind': 'threshold', 'params': {'CONFLICT_POOL_AFTER': 3600}, 'since': '未考', 'note': '冲突义务进池等待阈值（秒）', 'impl': 'derive.py:CONFLICT_POOL_AFTER'},
    {'id': 'threshold:derive.py:REVIEW_EXPAND_AFTER', 'kind': 'threshold', 'params': {'REVIEW_EXPAND_AFTER': 1800}, 'since': '未考', 'note': '审查义务扩面等待阈值（秒）', 'impl': 'derive.py:REVIEW_EXPAND_AFTER'},
    {'id': 'threshold:teamlib.py:CORE_LOW_REMAINING', 'kind': 'threshold', 'params': {'CORE_LOW_REMAINING': 100}, 'since': '未考', 'note': '核心配额低余量阈值', 'impl': 'teamlib.py:CORE_LOW_REMAINING'},
    {'id': 'threshold:rules/close.py:REJECT_MIN_SAMPLE', 'kind': 'threshold', 'params': {'REJECT_MIN_SAMPLE': 10}, 'since': '未考', 'note': '驳回率判读最小样本', 'impl': 'rules/close.py:REJECT_MIN_SAMPLE'},
    {'id': 'threshold:wholeskip.py:THRESHOLD', 'kind': 'threshold', 'params': {'THRESHOLD': 3}, 'since': '未考', 'note': '整跳检出阈值', 'impl': 'wholeskip.py:THRESHOLD'},
]
