# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-16 21:31 JST（epoch 1797424306）
- 结论：空，无卡住项
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：89（used 1571→1660，remaining 3340）

## 预期等待 1 项（不计卡住数）

- [expected_waiting] 板行 3596 #3596 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797442973（超 24h 未关再报），下游 #1497、#1891、#2406、#2651、#2705、#2761、#3392（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
