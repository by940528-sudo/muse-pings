# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-23 13:29 JST（epoch 1798000162）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 68→73，remaining 4927）
- 卡住 2 项（closed_issue_open_rows×1、progress_stalled×1）

## 卡住 2 项

- [progress_stalled] 板行 8615 （ops#911）#8615（owner bai8）进度停滞：最后进度 1797997958（epoch）、阶段「第十五轮完成」、已完成 15，指针 /home/hatch/workspace/team-next/progress/8615.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [closed_issue_open_rows] 板行 8378 （ops#895）ops#895 已 closed 但名下仍有 1 行 open（#8378）「[Git监控] 文员池归因超总量：完整窗未归因为负（590/1470/-880）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
