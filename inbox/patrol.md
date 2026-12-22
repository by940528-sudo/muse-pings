# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-23 04:37 JST（epoch 1797968222）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 284→285，remaining 4715）
- 卡住 3 项（closed_issue_open_rows×1、stale_entity×1、stale_unblocked×1）

## 卡住 3 项

- [stale_unblocked] 板行 8347 （ops#870）#8347（owner bai0）无未满足前置，静默起算=1797957664（max(updated=1797957664, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [closed_issue_open_rows] 板行 8509 （ops#899）ops#899 已 closed 但名下仍有 1 行 open（#8509）「[SW2.5开发][Q14/Q16] スナップショット Zod 検証と Even」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [stale_entity] 板行 8383 （ops#896）ops#896（单）非阻塞静默超 1.5 小时（起算=1797962482，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「[分派分析] 组织仓 issue#80 回答评论：逐条对应、分派与依赖路径」，静默可行动行 #8383（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账

## 久未更新归因计数

- stale_entity:issue:actionable-silent ×1
- stale_unblocked:bai0-queue-silent ×1
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 0 次/24h，已核销 5 次（核销行 #8472），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 1 次（核销行 #7527），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
