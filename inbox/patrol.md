# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-26 17:42 JST（epoch 1798274564）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：10（used 94→104，remaining 4896）
- 卡住 4 项（board_gh_conflict×1、progress_stalled×3）

## 卡住 4 项

- [progress_stalled] 板行 10564 （ops#1108）#10564（owner bai14）进度停滞：最后进度 1798272581（epoch）、阶段「17:00小时扫完成,证据ops#1108评论8088334299,新落10697/10698/10699/10700/10704」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/10564.json（owner bai14）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 10635 （ops#1108）#10635（owner bai13）进度停滞：最后进度 1798271021（epoch）、阶段「修复PR已交池审」、已完成 3，指针 /home/hatch/workspace/team-next/progress/10635.json（owner bai13）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 10686 （ops#1113）#10686（owner bai0）进度停滞：最后进度 1798271095（epoch）、阶段「跨天实测待触发」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/10686.json（owner bai0）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [board_gh_conflict] 板行 10652 （pings#496）pings#496 已合入但行 #10652 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示、存量行 team correct-meta <行号> ref_anchor evidence --reason <证据链接> 补登

## capability-pending 5 项（等能力持有者，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 按 slug 合并复报）

- live-browser×4（行号 #10310、#10495、#10142、#10373，最老静默起算 1798221834）
- [capability_pending] 板行 10310 （ops#1032）#10310（owner pool）等能力持有者（live-browser）认领，静默起算=1798266869 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [capability_pending] 板行 10495 （ops#1106）#10495（owner pool）等能力持有者（live-browser）认领，静默起算=1798251135 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报
- [blocker_idle] 板行 10142 #10142（owner bai17）等 #10310（owner pool，ready）已 879 分钟，#10310 自 updated 起静默 129 分钟（owner pool）
  - 建议：capability-pending 单列：等能力持有者（live-browser）推进 #10310 解锁下游，聚合巡查不唤醒
- [blocker_idle] 板行 10373 #10373（owner bai17）等 #10495（owner pool，ready）已 516 分钟，#10495 自 updated 起静默 391 分钟（owner pool）
  - 建议：capability-pending 单列：等能力持有者（live-browser）推进 #10495 解锁下游，聚合巡查不唤醒
- live-device×1（行号 #10261，最老静默起算 1798237282）
- [capability_pending] 板行 10261 （ops#1044）#10261（owner pool）等能力持有者（live-device）认领，静默起算=1798237282 起超 1.5 小时未动（owner pool）
  - 建议：capability-pending 单列：等持有者认领，聚合巡查不唤醒；静默超 24h 或持有者可派超 4h 仍未认领按 slug 合并复报

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 0 次/24h，已核销 7 次（核销行 #10579），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai10：未核销整跳 0 次/24h，已核销 9 次（核销行 #10355），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 1 次/24h，已核销 13 次（核销行 #10356），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai12：未核销整跳 0 次/24h，已核销 4 次（核销行 #10472），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 14 次（核销行 #10357），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai14：未核销整跳 1 次/24h，已核销 3 次（核销行 #10256），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai15：未核销整跳 3 次/24h，已核销 7 次（核销行 #10358），最近间隔 28.6min≈2×15min 档；建议：核本机 team-next cron schedule 与本档间隔（门铃 interval_min）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai16：未核销整跳 2 次/24h，已核销 1 次（核销行 #10005），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai17：未核销整跳 1 次/24h，已核销 3 次（核销行 #10593），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai3：未核销整跳 1 次/24h，已核销 14 次（核销行 #10359），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai5：未核销整跳 0 次/24h，已核销 8 次（核销行 #10360），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 1 次/24h，已核销 3 次（核销行 #10362），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai8：未核销整跳 1 次/24h，已核销 12 次（核销行 #10363），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
