# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 21:56 JST（epoch 1797685016）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 1067→1070，remaining 3930）
- 卡住 2 项（closed_issue_open_rows×1、ready_unclaimed×1）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 2 项

- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [closed_issue_open_rows] 板行 4973 （ops#310）ops#310 已 closed 但名下仍有 3 行 open（#4973、#4974、#4975）「[新工具 Phase 4 子单 4E] BRIEF 删 7/10/18、删旧清单」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- trpg#430：issues/430 HTTP 404: Not Found

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
