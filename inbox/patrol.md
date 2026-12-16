# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-16 19:35 JST（epoch 1797417343）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：107（used 1954→2061，remaining 2939）
- 卡住 2 项（board_gh_conflict×2）

## 卡住 2 项

- [board_gh_conflict] 板行 3725 （ops#493）ops#493 已关闭但行 #3725 未 done（owner bai5）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [board_gh_conflict] 板行 3732 （pings#190）pings#190 已合入但行 #3732 未 done（owner bai7）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 预期等待 1 项（不计卡住数）

- [expected_waiting] 板行 3596 #3596 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797442973（超 24h 未关再报），下游 #1497、#1891、#2406、#2651、#2705、#2761、#3392（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
