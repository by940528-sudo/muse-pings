# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 03:04 JST（epoch 1797617062）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 24→29，remaining 4971）
- 卡住 3 项（closed_issue_open_rows×1、progress_stalled×1、ready_unclaimed×1）

## 卡住 3 项

- [progress_stalled] 板行 4352 （ops#615）#4352（owner bai5）进度停滞：最后进度 1797615112（epoch）、阶段「修复PR246待池审;广播4483等全队份额」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/4352.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 4483 （ops#615）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [closed_issue_open_rows] 板行 4498 （ops#310）ops#310 已 closed 但名下仍有 2 行 open（#4498、#4499）「[新工具 Phase 4 子单 4E] BRIEF 删 7/10/18、删旧清单」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 30.8min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
