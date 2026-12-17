# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-17 12:28 JST（epoch 1797478089）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 238→238，remaining 4762）
- 卡住 1 项（zombie_issue×1）

## 卡住 1 项

- [zombie_issue] 板行 3871 （ops#538）ops#538 板行全 done（6 行）但 issue 仍 open「[游戏] 装机自动化：dev 变化自动装服务＋空间客户端（不再手动装机）」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 45.0min≈3×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：整跳 3 次/24h，最近间隔 45.0min≈3×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
