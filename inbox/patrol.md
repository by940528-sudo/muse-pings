# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 06:36 JST（epoch 1797716194）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 267→268，remaining 4732）
- 卡住 1 项（board_gh_conflict×1）

## 卡住 1 项

- [board_gh_conflict] 板行 5138 （ops#674）ops#674 已关闭但行 #5138 未 done（owner bai11）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
