# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-15 03:53 JST（epoch 1797274390）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：45（used 202→247，remaining 4753）
- 卡住 2 项（blocker_idle×2）

## 卡住 2 项

- [blocker_idle] 板行 2666 #2666（owner pool）等 #2706（owner pool，ready）已 667 分钟，#2706 自 updated 起静默 1098 分钟（owner pool）
  - 建议：催 pool 推进或收口 #2706（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2705 #2705（owner pool）等 #2704（owner pool，ready）已 1099 分钟，#2704 自 updated 起静默 1099 分钟；下游共 9 行受影响（#1497、#1503、#1891、#2241、#2405、#2406、#2651、#2705、#2761）（owner pool）
  - 建议：催 pool 推进或收口 #2704（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 预期等待 3 项（不计卡住数）

- [expected_waiting] 板行 2704 #2704 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797294821（超 24h 未关再报）（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 2706 #2706 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797294895（超 24h 未关再报）（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 3235 #3235 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797356526（超 24h 未关再报）（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
