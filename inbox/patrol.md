# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-24 18:35 JST（epoch 1798104946）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 65→68，remaining 4932）
- 卡住 5 项（blocker_idle×1、closed_issue_open_rows×1、stale_unblocked×3）

## 卡住 5 项

- [stale_unblocked] 板行 9072 （ops#927）#9072（owner bai0）无未满足前置，静默起算=1798093286（max(updated=1798093286, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9099 （ops#920）#9099（owner bai0）无未满足前置，静默起算=1798094195（max(updated=1798094195, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9230 （ops#885）#9230（owner bai0）无未满足前置，静默起算=1798098984（max(updated=1798098984, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9231 #9231（owner bai12）等 #9230（owner bai0，ready）已 91 分钟，#9230 自 updated 起静默 100 分钟（owner bai0）
  - 建议：催 bai0 推进或收口 #9230（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [closed_issue_open_rows] 板行 9253 （ops#931）ops#931 已 closed 但名下仍有 1 行 open（#9253）「[常设机制] 全单巡扫值班 2026-12-24 12:00–18:00 JST」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 久未更新归因计数

- stale_unblocked:bai0-queue-silent ×3
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
