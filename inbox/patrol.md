# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-26 19:49 JST（epoch 1798282190）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：9（used 308→317，remaining 4683）
- 卡住 31 项（blocker_idle×4、board_gh_conflict×2、owner_silent×2、stale_unblocked×23）
- 其中 pool 队列同根因 27 项合并一条聚合义务（pool ready 深度 46（深度构成：归因存量 1／能力门 37（confirmed 12＋suspected 25）／真可认领 8）／可派 8 人／额度 over 6 人／最老排队 44946 秒）

## 卡住 31 项

- [owner_silent] 板行 10142 （ops#1032）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 10373 （ops#1106）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [stale_unblocked] 板行 10399 （ops#1095）#10399（owner pool）无未满足前置，静默起算=1798274520（max(updated=1798274520, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10599 （ops#1037）#10599（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10601 （tssl#267）#10601（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10602 （ops#1052）#10602（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10603 （ops#1035）#10603（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10604 （ops#1097）#10604（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10605 （ops#1093）#10605（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10606 （ops#1052）#10606（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10607 （tssl#230）#10607（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10608 （tssl#252）#10608（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10609 （ops#1091）#10609（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10610 （ops#1057）#10610（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10611 （ops#1105）#10611（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10612 （ops#1058）#10612（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10613 （ops#1092）#10613（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10614 （tssl#233）#10614（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10615 （ops#1102）#10615（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10616 （tssl#203）#10616（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10617 （ops#1076）#10617（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10618 （ops#1046）#10618（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10626 （ops#1048）#10626（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10628 （ops#1048）#10628（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10726 （ops#1054）#10726（owner pool）无未满足前置，静默起算=1798276817（max(updated=1798276817, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 10221 #10221（owner pool）等 #10399（owner pool，ready）已 911 分钟，#10399 自 updated 起静默 128 分钟；下游共 16 行受影响（#9779、#9792、#9813、#9815、#9824、#9826、#9827、#9828、#9830、#10100、#10101、#10103、#10221、#10372、#10401、#10434）（owner pool）
  - 建议：催 pool 推进或收口 #10399（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10325 #10325（owner pool）等 #10611（owner pool，ready）已 306 分钟，#10611 自 updated 起静默 90 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10611（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10401 #10401（owner pool）等 #10399（owner pool，ready）已 911 分钟，#10399 自 updated 起静默 128 分钟；下游共 16 行受影响（#9779、#9792、#9813、#9815、#9824、#9826、#9827、#9828、#9830、#10100、#10101、#10103、#10221、#10372、#10401、#10434）（owner pool）
  - 建议：催 pool 推进或收口 #10399（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10727 #10727（owner pool）等 #10726（owner pool，ready）已 120 分钟，#10726 自 updated 起静默 90 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10726（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [board_gh_conflict] 板行 10780 （pings#499）pings#499 已合入但行 #10780 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示、存量行 team correct-meta <行号> ref_anchor evidence --reason <证据链接> 补登
- [board_gh_conflict] 板行 10782 （pings#508）pings#508 已合入但行 #10782 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示、存量行 team correct-meta <行号> ref_anchor evidence --reason <证据链接> 补登

## capability-pending 11 项（等能力持有者，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 按 slug 合并复报）

- live-browser×6（行号 #10260、#10310、#10495、#10513、#10142、#10373，最老静默起算 1798221834）
- [capability_pending] 板行 10260 （ops#1102）#10260（owner pool）等能力持有者（live-browser）认领，静默起算=1798276817 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [capability_pending] 板行 10310 （ops#1032）#10310（owner pool）等能力持有者（live-browser）认领，静默起算=1798266869 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [capability_pending] 板行 10495 （ops#1106）#10495（owner pool）等能力持有者（live-browser）认领，静默起算=1798251135 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [capability_pending] 板行 10513 （ops#1076）#10513（owner pool）等能力持有者（live-browser）认领，静默起算=1798276817 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [blocker_idle] 板行 10142 #10142（owner bai17）等 #10310（owner pool，ready）已 1006 分钟，#10310 自 updated 起静默 255 分钟（owner pool）
  - 建议：capability-pending 单列：等能力持有者（live-browser）推进 #10310 解锁下游，聚合巡查不唤醒
- [blocker_idle] 板行 10373 #10373（owner bai17）等 #10495（owner pool，ready）已 643 分钟，#10495 自 updated 起静默 518 分钟（owner pool）
  - 建议：capability-pending 单列：等能力持有者（live-browser）推进 #10495 解锁下游，聚合巡查不唤醒
- live-device×1（行号 #10261，最老静默起算 1798237282）
- [capability_pending] 板行 10261 （ops#1044）#10261（owner pool）等能力持有者（live-device）认领，静默起算=1798237282 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- supabase-mcp-deploy×1（行号 #10484，最老静默起算 1798273150）
- [capability_pending] 板行 10484 （ops#1072）#10484（owner pool）等能力持有者（supabase-mcp-deploy）认领，静默起算=1798273150 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- supabase-prod-db×1（行号 #10488，最老静默起算 1798269789）
- [capability_pending] 板行 10488 （ops#1094）#10488（owner pool）等能力持有者（supabase-prod-db）认领，静默起算=1798269789 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- sw25-dev-gm-pl-login×1（行号 #10587，最老静默起算 1798269800）
- [capability_pending] 板行 10587 （ops#1094）#10587（owner pool）等能力持有者（sw25-dev-gm-pl-login）认领，静默起算=1798269800 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- sw25-pl-dev-login×1（行号 #10389，最老静默起算 1798274520）
- [capability_pending] 板行 10389 （ops#1075）#10389（owner pool）等能力持有者（sw25-pl-dev-login）认领，静默起算=1798274520 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报

## pool 队列容量聚合（一条聚合义务）

- 同根因排队 27 项合并计数（pool ready 深度 46（深度构成：归因存量 1／能力门 37（confirmed 12＋suspected 25）／真可认领 8）／可派 8 人／额度 over 6 人／最老排队行 #10261 年龄 44946 秒）；逐项清单见上卡住段，不逐行派生归因行；新增/恶化/超 24h/产能恢复后仍未认领再报。

## 久未更新归因计数

- stale_unblocked:pool-unclaimed ×23
- pool 队列同根因聚合 ×27（一条聚合义务承接，不逐行派生归因行）
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 0 次/24h，已核销 5 次（核销行 #10579），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai10：未核销整跳 0 次/24h，已核销 9 次（核销行 #10355），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 10 次（核销行 #10356），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai12：未核销整跳 0 次/24h，已核销 4 次（核销行 #10472），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 11 次（核销行 #10357），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 1 次/24h，已核销 2 次（核销行 #10256），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai15：未核销整跳 1 次/24h，已核销 10 次（核销行 #10725），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 2 次/24h，已核销 3 次（核销行 #10593），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 2 次/24h，已核销 11 次（核销行 #10359），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai5：未核销整跳 0 次/24h，已核销 6 次（核销行 #10360），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 3 次/24h，已核销 3 次（核销行 #10362），最近间隔 30.9min≈2×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：未核销整跳 1 次/24h，已核销 11 次（核销行 #10363），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
