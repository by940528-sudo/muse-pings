# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-23 17:37 JST（epoch 1798015077）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 278→283，remaining 4717）
- 卡住 5 项（closed_issue_open_rows×2、progress_stalled×1、stale_unblocked×2）

## 卡住 5 项

- [progress_stalled] 板行 8615 （ops#911）#8615（owner bai8）进度停滞：最后进度 1798012998（epoch）、阶段「第十九轮完成待第二十轮」、已完成 19，指针 /home/hatch/workspace/team-next/progress/8615.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 8681 （ops#914）#8681（owner bai0）无未满足前置，静默起算=1798006766（max(updated=1798006766, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 8686 （ops#917）#8686（owner bai0）无未满足前置，静默起算=1798008322（max(updated=1798008322, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [closed_issue_open_rows] 板行 8383 （ops#896）ops#896 已 closed 但名下仍有 1 行 open（#8383）「[分派分析] 组织仓 issue#80 回答评论：逐条对应、分派与依赖路径」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 8697 （ops#919）ops#919 已 closed 但名下仍有 1 行 open（#8697）「[小说] 回合头新增附录：最近3段玩家输入与正文原文全文按序附入（子标题用文件名」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 久未更新归因计数

- stale_unblocked:bai0-queue-silent ×2
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
