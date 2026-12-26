# 存量迁移演练报告

- 旧板面总行数：83
- 迁移后行数：81
- 丢弃行数：2

## ledger 校验

- 结果：未通过
- 详情：ledger.Board 打开失败：数值列非法: invalid literal for int() with base 10: '9779,10098,10416,10432,10438'
- 冲突说明：旧板面 13 行 blocked_by 为逗号多值列表，ledger.parse_row 只收单个整数，derive 契约却按列表设计；本工具直搬不截断不猜，待父 agent 裁定（建议 ledger 的 blocked_by 改收逗号列表，与 derive 对齐）。

## 丢弃行清单（id＋标题＋理由）

- 10783｜[问] 静默确认：bai7 请回岗落戳；【点名推进义务】办结本行前先判本事项还在等谁：等具体成员的，先落指名行给该成员（写清等他做什么）再关本行；等外部条件的，写明等什么、到期动作（gate/blocked_by）；只核销本行、事项未推进的关行不算处置（by940528-sudo/muse-ops#509）｜kind=silence
- 10784｜[问] 静默确认：bai17 请回岗落戳；【点名推进义务】办结本行前先判本事项还在等谁：等具体成员的，先落指名行给该成员（写清等他做什么）再关本行；等外部条件的，写明等什么、到期动作（gate/blocked_by）；只核销本行、事项未推进的关行不算处置（by940528-sudo/muse-ops#509）｜kind=silence

## kind 推断清单（空 kind → work）

- 10261｜[SW2.5][F25] 実機確認残件：スマホDiscord内（iPhone/iPad/Android）地図移動・2本指拡大の確認と、結果のops#1044回帖・README F25行⬜同期（開発DB適用・画像配置・PL表示は2026-12-25確認済み、板行9865証拠参照。本番不触）
- 10401｜[SW2.5][F72承接] 進み具合の時計 施工（板行10102前置未满足gate后done的承接：F63残件板行10399 done、StageFrame入dev后，按docs/muse/tasks/F72-clocks.md施工并落池审；F30形未定部分按指示書当时状态核。出处 ops#1100、板行10102，证据 https://github.com/by940528-sudo/muse-ops/issues/1100#issuecomment-8074726439 ）
- 10733｜全单巡扫值班 2026-12-26 18:00-24:00 JST（ref ops#1116 规则正本全文与交接要点，认领后立即首轮全扫含组织仓PR、其后每小时全扫，24:00换班新开00-06单落池行excluded带本班认领人）
- 10734｜[承接][gap补登] muse-pings PR#509 合入后补登板行10704 gap_category=missing_derivation 并读回（证据 ops#1068 comment 8088805601；10716 承接）
- 10777｜TSSL-ISI/sword-world-2-5-1#271 F50アビス強化 PR 競合解消承接：作者bai13侧同步dev解README生成区間競合、status:gen作り直し後push新頭、届き次第pool復審（verdict changes@3330df1f）

## created 兜底清单（meta 无 created_at，用 updated）

（无）

## meta 丢弃键统计（出现次数）

| 键 | 次数 |
|---|---|
| origin | 83 |
| idem | 77 |
| unblocked_at | 31 |
| supersedes | 23 |
| gate_reason | 21 |
| gated_at | 21 |
| gated_by | 21 |
| corrected_at | 15 |
| corrected_by | 15 |
| corrected_from | 15 |
| corrected_key | 15 |
| corrected_reason | 15 |
| dispatched | 12 |
| progress | 12 |
| progress_at | 11 |
| progress_done | 8 |
| progress_stage | 8 |
| progress_total | 8 |
| note | 7 |
| detected_at | 4 |
| author | 4 |
| no_default | 4 |
| parties | 4 |
| returned_at | 3 |
| returned_from | 3 |
| stale_lease | 3 |
| idem_explicit | 3 |
| fp | 3 |
| fp_inputs | 3 |
| patrol_closed | 3 |
| progress_owner | 3 |
| progress_row_id | 3 |
| progress_stalled | 3 |
| supersede_cross_ref_reason | 2 |
| rewired_actor | 2 |
| rewired_at | 2 |
| rewired_from | 2 |
| rewired_to | 2 |
| escape_proposal_at | 2 |
| escape_proposal_by | 2 |
| escape_proposal_mode | 2 |
| escape_proposal_reason | 2 |
| member | 2 |
| ref_anchor | 1 |
| bai0_reason | 1 |
| due_alerted | 1 |
| assignable_count | 1 |
| attribution | 1 |
| attribution_count | 1 |
| capability_confirmed_count | 1 |
| capability_count | 1 |
| capability_suspected_count | 1 |
| claimable_count | 1 |
| oldest_queue_age_sec | 1 |
| oldest_row_id | 1 |
| over_count | 1 |
| pool_queue | 1 |
| pool_ready_depth | 1 |
| queue_count | 1 |
| queue_fp | 1 |
| queue_inputs | 1 |
| queue_row_ids | 1 |
| patrol_changed | 1 |
| patrol_fp | 1 |
| patrol_hash | 1 |
| patrol_inputs | 1 |
| patrol_prev_fp | 1 |
| wholeskip_count | 1 |
| wholeskip_hits | 1 |
| wholeskip_last | 1 |
| wholeskip_prev_row | 1 |
| wholeskip_window_h | 1 |
