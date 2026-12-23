# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-24 04:10 JST（epoch 1798053031）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 548→556，remaining 4444）
- 卡住 1 项（stale_entity×1）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 1 项

- [stale_entity] （sw#101）sw#101（单）非阻塞静默超 1.5 小时（起算=1798047361，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「Notion DB 不完全」，无实质活板行（owner pool）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账

## 久未更新归因计数

- stale_entity:issue:no-actionable-row ×1
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- tssl#133：issues/133 HTTP 404: TSSL-ISI/sword-world-2-5-1#133 不在组织仓状态发布面（generated_at=1798053029）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
