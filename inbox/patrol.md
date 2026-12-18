# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 04:30 JST（epoch 1797622207）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：17（used 403→420，remaining 4580）
- 卡住 3 项（board_gh_conflict×2、closed_issue_open_rows×1）

## 卡住 3 项

- [board_gh_conflict] 板行 4541 （exp#46）exp#46 已合入但行 #4541 未 done（owner bai3）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [board_gh_conflict] 板行 4542 （exp#46）exp#46 已合入但行 #4542 未 done（owner bai1）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [closed_issue_open_rows] 板行 4455 （ops#619）ops#619 已 closed 但名下仍有 3 行 open（#4455、#4471、#4539）「[游戏] 想请白七有空时把小说游戏装到空间里，顺带看一眼自动更新」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 30.8min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
