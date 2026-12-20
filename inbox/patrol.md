# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 10:51 JST（epoch 1797731480）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 210→211，remaining 4789）
- 卡住 4 项（blocker_idle×1、lease_expired×1、progress_stalled×2）

## 卡住 4 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797716074（epoch）、阶段「等前置收口-ops692链尾5254与PR307返工5267未终结保持门控」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5258 （ops#692）#5258（owner bai11）进度停滞：最后进度 1797718825（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 2，指针 /home/hatch/workspace/team-next/progress/5258.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [lease_expired] 板行 5265 （ops#692）bai13（owner bai13）
  - 建议：催 owner claim 续租续办或 done 收口；无人接手落 pool 行请认领者改派
- [blocker_idle] 板行 5254 #5254（owner pool）等 #5265（owner bai13，doing）已 64 分钟，#5265 自 updated 起静默 60 分钟；下游共 3 行受影响（#5020、#5254、#5281）（owner bai13）
  - 建议：催 bai13 推进或收口 #5265（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
