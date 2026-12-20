# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 09:42 JST（epoch 1797727361）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 148→149，remaining 4851）
- 卡住 3 项（progress_stalled×2、stale_entity×1）

## 卡住 3 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797716074（epoch）、阶段「等前置收口-ops692链尾5254与PR307返工5267未终结保持门控」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5258 （ops#692）#5258（owner bai11）进度停滞：最后进度 1797718825（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 2，指针 /home/hatch/workspace/team-next/progress/5258.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_entity] 板行 5254 （ops#692）ops#692（单）非阻塞静默超 1.5 小时（起算=1797720853，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「复盘 ops#674 广播份额卡死循环：给检查机制装脱离口（工具层、去中心化）」，活行 #5254、#5258、#5265、#5266、#5274、#5277、#5278（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
