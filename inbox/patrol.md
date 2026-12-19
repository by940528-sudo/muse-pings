# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 15:39 JST（epoch 1797662345）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：26（used 1071→1097，remaining 3903）
- 卡住 3 项（board_gh_conflict×1、closed_issue_open_rows×2）

## 卡住 3 项

- [board_gh_conflict] 板行 4648 （pings#261）pings#261 已合入但行 #4648 未 done（owner bai7）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [closed_issue_open_rows] 板行 4650 （ops#645）ops#645 已 closed 但名下仍有 1 行 open（#4650）「[工具重构二轮] 开关统一登记 flags 入口与到期规则（终稿第11条）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）
- [closed_issue_open_rows] 板行 4651 （ops#648）ops#648 已 closed 但名下仍有 1 行 open（#4651）「[工具重构二轮] 单写者声明入 store 与 lint 报红（终稿第12条）」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
