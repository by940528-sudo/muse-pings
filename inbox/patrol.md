# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-15 05:45 JST（epoch 1797281117）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：42（used 519→561，remaining 4439）
- 卡住 4 项（blocker_idle×1、ready_unclaimed×1、zombie_issue×2）

## 卡住 4 项

- [blocker_idle] 板行 2077 #2077（owner pool）等 #2305（owner pool，ready）已 1815 分钟，#2305 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #2305（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 2305 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [zombie_issue] 板行 3165 （ops#475）ops#475 板行全 done（1 行）但 issue 仍 open「[CI下架子单1/4] 各仓删 CI 工作流（逐仓读回 .github/work」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后
- [zombie_issue] 板行 3166 （ops#476）ops#476 板行全 done（1 行）但 issue 仍 open「[CI下架子单2/4] spec＋BRIEF 清 CI 条款、改本地检查证据口径」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后

## 预期等待 3 项（不计卡住数）

- [expected_waiting] 板行 2704 #2704 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797294821（超 24h 未关再报），下游 #1497、#1503、#1891、#2241、#2405、#2406、#2651、#2705、#2761（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 2706 #2706 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797294895（超 24h 未关再报），下游 #2666（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 3235 #3235 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797356526（超 24h 未关再报），下游 无（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
