# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 22:26 JST（epoch 1797859598）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 370→378，remaining 4622）
- 卡住 24 项（blocker_idle×10、progress_stalled×2、ready_unclaimed×3、stale_unblocked×9）

## 卡住 24 项

- [progress_stalled] 板行 6548 （sw#33）#6548（owner bai3）进度停滞：最后进度 1797857491（epoch）、阶段「审查」、已完成 1/3，指针 /home/hatch/workspace/team-next/progress/6548.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 6568 （ops#801）#6568（owner bai9）进度停滞：最后进度 1797857524（epoch）、阶段「blocked」、已完成 1/2，指针 /home/hatch/workspace/team-next/progress/6568.json（owner bai9）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 6304 （ops#801）#6304（owner pool）无未满足前置，静默起算=1797848487（max(updated=1797848487, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6309 （ops#801）#6309（owner pool）无未满足前置，静默起算=1797848854（max(updated=1797848854, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6310 （ops#801）#6310（owner pool）无未满足前置，静默起算=1797848537（max(updated=1797848537, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6314 （ops#801）#6314（owner pool）无未满足前置，静默起算=1797848584（max(updated=1797848584, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6315 （ops#801）#6315（owner pool）无未满足前置，静默起算=1797848594（max(updated=1797848594, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6316 （ops#801）#6316（owner pool）无未满足前置，静默起算=1797848604（max(updated=1797848604, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6327 （ops#801）#6327（owner pool）无未满足前置，静默起算=1797848854（max(updated=1797848854, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6331 （ops#801）#6331（owner pool）无未满足前置，静默起算=1797848724（max(updated=1797848724, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 6432 （ops#801）#6432（owner pool）无未满足前置，静默起算=1797852716（max(updated=1797852716, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6304（owner pool，ready）已 149 分钟，#6304 自 updated 起静默 185 分钟；下游共 3 行受影响（#6073、#6074、#6305）（owner pool）
  - 建议：催 pool 推进或收口 #6304（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6309（owner pool，ready）已 149 分钟，#6309 自 updated 起静默 179 分钟；下游共 3 行受影响（#6073、#6074、#6320）（owner pool）
  - 建议：催 pool 推进或收口 #6309（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6310（owner pool，ready）已 149 分钟，#6310 自 updated 起静默 184 分钟；下游共 2 行受影响（#6073、#6074）（owner pool）
  - 建议：催 pool 推进或收口 #6310（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6314（owner pool，ready）已 149 分钟，#6314 自 updated 起静默 183 分钟；下游共 2 行受影响（#6073、#6074）（owner pool）
  - 建议：催 pool 推进或收口 #6314（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6315（owner pool，ready）已 149 分钟，#6315 自 updated 起静默 183 分钟；下游共 2 行受影响（#6073、#6074）（owner pool）
  - 建议：催 pool 推进或收口 #6315（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6316（owner pool，ready）已 149 分钟，#6316 自 updated 起静默 183 分钟；下游共 2 行受影响（#6073、#6074）（owner pool）
  - 建议：催 pool 推进或收口 #6316（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6327（owner pool，ready）已 149 分钟，#6327 自 updated 起静默 179 分钟；下游共 2 行受影响（#6073、#6074）（owner pool）
  - 建议：催 pool 推进或收口 #6327（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6073 #6073（owner bai8）等 #6331（owner pool，ready）已 149 分钟，#6331 自 updated 起静默 181 分钟；下游共 2 行受影响（#6073、#6074）（owner pool）
  - 建议：催 pool 推进或收口 #6331（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6305 #6305（owner pool）等 #6304（owner pool，ready）已 185 分钟，#6304 自 updated 起静默 185 分钟；下游共 3 行受影响（#6073、#6074、#6305）（owner pool）
  - 建议：催 pool 推进或收口 #6304（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 6320 #6320（owner pool）等 #6309（owner pool，ready）已 182 分钟，#6309 自 updated 起静默 179 分钟；下游共 3 行受影响（#6073、#6074、#6320）（owner pool）
  - 建议：催 pool 推进或收口 #6309（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 6528 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai2）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 6567 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai1、bai2、bai12）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [ready_unclaimed] 板行 6618 （ops#717）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai1、bai2、bai3、bai4、bai5、bai6、bai7、bai8、bai9、bai10、bai11、bai12、bai14、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 久未更新归因计数

- stale_unblocked:pool-unclaimed ×9
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：未核销整跳 0 次/24h，已核销 3 次（核销行 #6515），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai11：未核销整跳 2 次/24h，已核销 5 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 2 次/24h，已核销 2 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 3 次（核销行 #6061），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 0 次/24h，已核销 5 次（核销行 #6213），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
