# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 13:46 JST（epoch 1797655600）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：11（used 271→282，remaining 4718）
- 卡住 1 项（closed_issue_open_rows×1）

## 卡住 1 项

- [closed_issue_open_rows] 板行 4551 （ops#637）ops#637 已 closed 但名下仍有 1 行 open（#4551）「[工具重构二轮] 拆分与分派：依据外审设计与裁决拆子单、分析依赖、撒出后关单」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 4 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
