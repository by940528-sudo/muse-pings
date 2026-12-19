# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:18 JST（epoch 1797671892）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：23（used 342→365，remaining 4635）
- 卡住 2 项（board_gh_conflict×1、closed_issue_open_rows×1）

## 卡住 2 项

- [board_gh_conflict] 板行 4731 （pings#256）pings#256 已关闭但行 #4731 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [closed_issue_open_rows] 板行 4771 （ops#310）ops#310 已 closed 但名下仍有 1 行 open（#4771）「[新工具 Phase 4 子单 4E] BRIEF 删 7/10/18、删旧清单」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
