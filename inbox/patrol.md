# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-24 01:31 JST（epoch 1798043513）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：4（used 40→44，remaining 4956）
- 卡住 2 项（blocker_idle×1、stale_unblocked×1）

## 卡住 2 项

- [stale_unblocked] 板行 8445 （ops#894）#8445（owner bai0）无未满足前置，静默起算=1798035815（max(updated=1798035815, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 8347 #8347（owner bai0）等 #8445（owner bai0，ready）已 1253 分钟，#8445 自 updated 起静默 128 分钟；下游共 3 行受影响（#7854、#8347、#8600）（owner bai0）
  - 建议：催 bai0 推进或收口 #8445（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 久未更新归因计数

- stale_unblocked:bai0-queue-silent ×1
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
