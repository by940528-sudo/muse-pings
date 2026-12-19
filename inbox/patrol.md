# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 00:58 JST（epoch 1797695902）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 656→664，remaining 4336）
- 卡住 7 项（blocker_idle×2、board_gh_conflict×1、closed_issue_open_rows×1、progress_stalled×2、ready_unclaimed×1）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 7 项

- [progress_stalled] 板行 4902 （ops#674）#4902（owner bai11）进度停滞：最后进度 1797687408（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/4902.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797692840（epoch）、阶段「等前置收口-已重新门控」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 4939 #4939（owner pool）等 #4902（owner bai11，doing）已 159 分钟，#4902 自 updated 起静默 141 分钟；下游共 2 行受影响（#4939、#4999）（owner bai11）
  - 建议：催 bai11 推进或收口 #4902（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 4999 #4999（owner bai11）等 #4902（owner bai11，doing）已 143 分钟，#4902 自 updated 起静默 141 分钟；下游共 2 行受影响（#4939、#4999）（owner bai11）
  - 建议：催 bai11 推进或收口 #4902（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [board_gh_conflict] 板行 5112 （ops#499）ops#499 已关闭但行 #5112 未 done（owner bai4）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [closed_issue_open_rows] 板行 5118 （ops#537）ops#537 已 closed 但名下仍有 1 行 open（#5118）「[工具] 巡查补反向僵尸：单已关行未收要检出并自动落收尾行」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到
- ops#686：issues/686 HTTP 404: by940528-sudo/muse-ops#686 不在 world facts（generated_at=1797695504）
- pings#298：issues/298 HTTP 404: by940528-sudo/muse-pings#298 不在 world facts（generated_at=1797695504）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
