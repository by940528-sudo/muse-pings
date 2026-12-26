# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-26 12:04 JST（epoch 1798254293）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 243→243，remaining 4757）
- 卡住 36 项（blocker_idle×2、owner_silent×6、progress_stalled×1、stale_entity×4、stale_unblocked×23）
- 其中 pool 队列同根因 25 项合并一条聚合义务（pool ready 深度 36（深度构成：归因存量 4／能力门 28（confirmed 28＋suspected 0）／真可认领 4）／可派 3 人／额度 over 7 人／最老排队 18006 秒）

## 卡住 36 项

- [progress_stalled] 板行 10505 （ops#1094）#10505（owner bai15）进度停滞：最后进度 1798252007（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/10505.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [owner_silent] 板行 9968 （ops#1069）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 10034 （tssl#199）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 10113 （ops#1054）bai9（owner bai9）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 10142 （ops#1032）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 10264 （ops#1065）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 10373 （ops#1106）bai17（owner bai17）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [stale_unblocked] 板行 10055 （ops#1046）#10055（owner pool）无未满足前置，静默起算=1798236319（max(updated=1798236319, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10151 （ops#1076）#10151（owner pool）无未满足前置，静默起算=1798236330（max(updated=1798236330, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10190 （tssl#203）#10190（owner pool）无未满足前置，静默起算=1798236340（max(updated=1798236340, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10238 （ops#1068）#10238（owner pool）无未满足前置，静默起算=1798236351（max(updated=1798236351, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10248 （ops#1102）#10248（owner pool）无未满足前置，静默起算=1798236373（max(updated=1798236373, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10260 （ops#1102）#10260（owner pool）无未满足前置，静默起算=1798237266（max(updated=1798237266, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10261 （ops#1044）#10261（owner pool）无未满足前置，静默起算=1798237282（max(updated=1798237282, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10292 （tssl#233）#10292（owner pool）无未满足前置，静默起算=1798236383（max(updated=1798236383, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10308 （ops#1092）#10308（owner pool）无未满足前置，静默起算=1798236394（max(updated=1798236394, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10310 （ops#1032）#10310（owner pool）无未满足前置，静默起算=1798237299（max(updated=1798237299, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10312 （ops#1058）#10312（owner pool）无未满足前置，静默起算=1798236405（max(updated=1798236405, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10324 （ops#1105）#10324（owner pool）无未满足前置，静默起算=1798236416（max(updated=1798236416, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10328 （ops#1057）#10328（owner pool）无未满足前置，静默起算=1798236426（max(updated=1798236426, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10332 （ops#1091）#10332（owner pool）无未满足前置，静默起算=1798236436（max(updated=1798236436, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10335 （tssl#252）#10335（owner pool）无未满足前置，静默起算=1798236447（max(updated=1798236447, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10365 （tssl#230）#10365（owner pool）无未满足前置，静默起算=1798236458（max(updated=1798236458, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10389 （ops#1075）#10389（owner pool）无未满足前置，静默起算=1798237316（max(updated=1798237316, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10418 #10418（owner pool）无未满足前置，静默起算=1798248478（max(updated=1798248478, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10426 （ops#1052）#10426（owner pool）无未满足前置，静默起算=1798236921（max(updated=1798236921, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10435 （ops#1093）#10435（owner pool）无未满足前置，静默起算=1798236938（max(updated=1798236938, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10440 （ops#1097）#10440（owner pool）无未满足前置，静默起算=1798236951（max(updated=1798236951, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10487 （ops#1048）#10487（owner pool）无未满足前置，静默起算=1798242455（max(updated=1798242455, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 10501 （ops#1095）#10501（owner pool）无未满足前置，静默起算=1798244405（max(updated=1798244405, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 10142 #10142（owner bai17）等 #10310（owner pool，ready）已 541 分钟，#10310 自 updated 起静默 283 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10310（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 10325 #10325（owner pool）等 #10324（owner pool，ready）已 540 分钟，#10324 自 updated 起静默 298 分钟（owner pool）
  - 建议：催 pool 推进或收口 #10324（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [stale_entity] 板行 10434 （ops#1035）ops#1035（单）非阻塞静默超 1.5 小时（起算=1798244392，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5][F33] 出来事からバトルを始める」，静默可行动行 #10496（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 10475 （ops#1067）ops#1067（单）非阻塞静默超 1.5 小时（起算=1798244397，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5][D09] 原典との照合（D）」，静默可行动行 #10475（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 10445 （ops#1107）ops#1107（单）非阻塞静默超 1.5 小时（起算=1798248503，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[常设机制] 全单巡扫值班 2026-12-26 06:00–12:00 JST」，静默可行动行 #10445（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_entity] 板行 10372 （ops#1106）ops#1106（单）非阻塞静默超 1.5 小时（起算=1798248821，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[SW2.5][F64残件] 記録帳§3-6/§3-7＋tssl#254合入後開」，静默可行动行 #10495（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账

## relay-pending 3 项（blocker owner=bai0，聚合巡查不唤醒；blocker 静默超 24h 恢复聚合报告）

- [blocker_idle] 板行 10113 #10113（owner bai9）等 #10408（owner bai0，ready）已 417 分钟，#10408 自 updated 起静默 417 分钟（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #10408，聚合巡查不重复唤醒，静默超 24h 恢复报告
- [blocker_idle] 板行 10264 #10264（owner bai17）等 #10483（owner bai0，ready）已 200 分钟，#10483 自 updated 起静默 201 分钟（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #10483，聚合巡查不重复唤醒，静默超 24h 恢复报告
- [blocker_idle] 板行 10399 #10399（owner pool）等 #10456（owner bai0，ready）已 255 分钟，#10456 自 updated 起静默 256 分钟；下游共 17 行受影响（#9779、#9792、#9813、#9815、#9824、#9826、#9827、#9828、#9830、#10100、#10101、#10103、#10221、#10372、#10399、#10401、#10434）（owner bai0）
  - 建议：relay-pending：等 bai0 推进或收口 #10456，聚合巡查不重复唤醒，静默超 24h 恢复报告

## pool 队列容量聚合（一条聚合义务）

- 同根因排队 25 项合并计数（pool ready 深度 36（深度构成：归因存量 4／能力门 28（confirmed 28＋suspected 0）／真可认领 4）／可派 3 人／额度 over 7 人／最老排队行 #10055 年龄 18006 秒）；逐项清单见上卡住段，不逐行派生归因行；新增/恶化/超 24h/产能恢复后仍未认领再报。

## 久未更新归因计数

- stale_entity:issue:actionable-silent ×4
- stale_unblocked:attribution-row ×2
- stale_unblocked:pool-unclaimed ×21
- pool 队列同根因聚合 ×25（一条聚合义务承接，不逐行派生归因行）
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 2 次/24h，已核销 8 次（核销行 #10273），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai10：未核销整跳 0 次/24h，已核销 13 次（核销行 #10355），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 17 次（核销行 #10356），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai12：未核销整跳 0 次/24h，已核销 4 次（核销行 #10472），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 21 次（核销行 #10357），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 1 次/24h，已核销 5 次（核销行 #10256），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai15：未核销整跳 2 次/24h，已核销 8 次（核销行 #10358），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai16：未核销整跳 2 次/24h，已核销 3 次（核销行 #10005），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 2 次/24h，已核销 2 次（核销行 #9901），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 1 次/24h，已核销 16 次（核销行 #10359），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai5：未核销整跳 0 次/24h，已核销 16 次（核销行 #10360），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai6：未核销整跳 0 次/24h，已核销 3 次（核销行 #10361），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 1 次/24h，已核销 3 次（核销行 #10362），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai8：未核销整跳 1 次/24h，已核销 13 次（核销行 #10363），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 3 次/24h，最近间隔 104.5min≈7×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
