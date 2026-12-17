# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-17 17:36 JST（epoch 1797496596）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 553→553，remaining 4447）
- 卡住 1 项（zombie_issue×1）

## 卡住 1 项

- [zombie_issue] 板行 3952 （ops#541）ops#541 板行全 done（8 行）但 issue 仍 open「[游戏] 测试工作台实测：全链跑通与可用性评估」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 45.0min≈3×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：整跳 3 次/24h，最近间隔 45.0min≈3×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
