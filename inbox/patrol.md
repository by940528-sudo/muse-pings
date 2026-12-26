# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-26 18:21 JST（epoch 1798276870）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 828→828，remaining 4172）
- 卡住 5 项（closed_issue_open_rows×1、progress_stalled×3、stale_unblocked×1）
- 其中 pool 队列同根因 1 项合并一条聚合义务（pool ready 深度 46（深度构成：归因存量 1／能力门 36（confirmed 10＋suspected 26）／真可认领 9）／可派 5 人／额度 over 6 人／最老排队 39626 秒）

## 卡住 5 项

- [progress_stalled] 板行 10630 （ops#1044）#10630（owner bai14）进度停滞：最后进度 1798273922（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/10630.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 10707 （pings#502）#10707（owner bai17）进度停滞：最后进度 1798274700（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/10707.json（owner bai17）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 10712 （pings#499）#10712（owner bai14）进度停滞：最后进度 1798274681（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/10712.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 10692 （ops#1067）#10692（owner pool）无未满足前置，静默起算=1798271470（max(updated=1798271470, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [closed_issue_open_rows] 板行 10713 （ops#1109）ops#1109 已 closed 但名下仍有 1 行 open（#10713）「[机制][SW2.5] 能力门部署行重拆：函数部署抽指名bai0批量行、原行改部」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## capability-pending 7 项（等能力持有者，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 按 slug 合并复报）

- live-browser×4（行号 #10310、#10495、#10142、#10373，最老静默起算 1798221834）
- [capability_pending] 板行 10310 （ops#1032）#10310（owner pool）等能力持有者（live-browser）认领，静默起算=1798266869 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [capability_pending] 板行 10495 （ops#1106）#10495（owner pool）等能力持有者（live-browser）认领，静默起算=1798251135 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [blocker_idle] 板行 10142 #10142（owner bai17）等 #10310（owner pool，ready）已 917 分钟，#10310 自 updated 起静默 167 分钟（owner pool）
  - 建议：capability-pending 单列：等能力持有者（live-browser）推进 #10310 解锁下游，聚合巡查不唤醒
- [blocker_idle] 板行 10373 #10373（owner bai17）等 #10495（owner pool，ready）已 554 分钟，#10495 自 updated 起静默 429 分钟（owner pool）
  - 建议：capability-pending 单列：等能力持有者（live-browser）推进 #10495 解锁下游，聚合巡查不唤醒
- live-device×1（行号 #10261，最老静默起算 1798237282）
- [capability_pending] 板行 10261 （ops#1044）#10261（owner pool）等能力持有者（live-device）认领，静默起算=1798237282 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- supabase-prod-db×1（行号 #10488，最老静默起算 1798269789）
- [capability_pending] 板行 10488 （ops#1094）#10488（owner pool）等能力持有者（supabase-prod-db）认领，静默起算=1798269789 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- sw25-dev-gm-pl-login×1（行号 #10587，最老静默起算 1798269800）
- [capability_pending] 板行 10587 （ops#1094）#10587（owner pool）等能力持有者（sw25-dev-gm-pl-login）认领，静默起算=1798269800 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报

## pool 队列容量聚合（一条聚合义务）

- 同根因排队 1 项合并计数（pool ready 深度 46（深度构成：归因存量 1／能力门 36（confirmed 10＋suspected 26）／真可认领 9）／可派 5 人／额度 over 6 人／最老排队行 #10261 年龄 39626 秒）；逐项清单见上卡住段，不逐行派生归因行；新增/恶化/超 24h/产能恢复后仍未认领再报。

## 久未更新归因计数

- stale_unblocked:pool-unclaimed ×1
- pool 队列同根因聚合 ×1（一条聚合义务承接，不逐行派生归因行）
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 0 次/24h，已核销 6 次（核销行 #10579），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai10：未核销整跳 0 次/24h，已核销 9 次（核销行 #10355），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 12 次（核销行 #10356），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai12：未核销整跳 0 次/24h，已核销 4 次（核销行 #10472），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 13 次（核销行 #10357），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 1 次/24h，已核销 3 次（核销行 #10256），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai15：未核销整跳 1 次/24h，已核销 10 次（核销行 #10725），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 2 次/24h，已核销 3 次（核销行 #10593），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 1 次/24h，已核销 13 次（核销行 #10359），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai5：未核销整跳 0 次/24h，已核销 8 次（核销行 #10360），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 2 次/24h，已核销 3 次（核销行 #10362），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai8：未核销整跳 1 次/24h，已核销 12 次（核销行 #10363），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
