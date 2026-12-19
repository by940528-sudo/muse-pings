# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 01:31 JST（epoch 1797697894）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 294→296，remaining 4704）
- 卡住 6 项（blocker_idle×2、board_gh_conflict×1、closed_issue_open_rows×1、progress_stalled×1、ready_unclaimed×1）

## 卡住 6 项

- [progress_stalled] 板行 4902 （ops#674）#4902（owner bai11）进度停滞：最后进度 1797687408（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/4902.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 4939 #4939（owner pool）等 #4902（owner bai11，doing）已 192 分钟，#4902 自 updated 起静默 174 分钟；下游共 3 行受影响（#4939、#4999、#5020）（owner bai11）
  - 建议：催 bai11 推进或收口 #4902（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 4999 #4999（owner bai11）等 #4902（owner bai11，doing）已 176 分钟，#4902 自 updated 起静默 174 分钟；下游共 3 行受影响（#4939、#4999、#5020）（owner bai11）
  - 建议：催 bai11 推进或收口 #4902（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [board_gh_conflict] 板行 5118 （ops#537）ops#537 已关闭但行 #5118 未 done（owner bai10）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [closed_issue_open_rows] 板行 5135 （ops#286）ops#286 已 closed 但名下仍有 2 行 open（#5135、#5136）「[新工具 Phase 0 子单 0A] 巡查 Actions 首跑 dispat」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
