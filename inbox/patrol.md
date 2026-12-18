# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-18 18:30 JST（epoch 1797586232）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：36（used 835→871，remaining 4129）
- 卡住 2 项（closed_issue_open_rows×1、stale_entity×1）

## 卡住 2 项

- [closed_issue_open_rows] 板行 4302 （ops#538）ops#538 已 closed 但名下仍有 1 行 open（#4302）「[游戏] 装机自动化：dev 变化自动装服务＋空间客户端（不再手动装机）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [stale_entity] （trpg#422）trpg#422（PR）非阻塞但最后更新超 2 小时「[bai6] guard 落行 ref 由已关 ops#538 改指常设回执单 」，无实质活板行（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 31.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 28.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
