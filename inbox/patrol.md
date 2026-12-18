# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-18 19:28 JST（epoch 1797589722）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：7（used 466→473，remaining 4527）
- 卡住 2 项（closed_issue_open_rows×1、progress_stalled×1）

## 卡住 2 项

- [progress_stalled] 板行 4242 （pings#220）#4242（owner bai12）进度停滞：最后进度 1797587790（epoch）、阶段「挂起续审已发帖等bai3新头」、已完成 1/1，指针 /home/hatch/workspace/team-next/progress/4242.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [closed_issue_open_rows] 板行 4329 （ops#576）ops#576 已 closed 但名下仍有 1 行 open（#4329）「[游戏] 空间客户端同步常设回执单：guard 自动落行 ref 改指本单（不再」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 31.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 28.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
