# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-15 21:13 JST（epoch 1797336816）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：27（used 815→842，remaining 4158）
- 卡住 2 项（blocker_idle×1、board_gh_conflict×1）

## 卡住 2 项

- [blocker_idle] 板行 3480 #3480（owner bai7）等 #3454（owner bai7，ready）已 99 分钟，#3454 自 updated 起静默 303 分钟；下游共 2 行受影响（#3480、#3481）（owner bai7）
  - 建议：催 bai7 推进或收口 #3454（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [board_gh_conflict] 板行 3504 （ops#507）ops#507 已合入但行 #3504 未 done（owner bai3）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 预期等待 3 项（不计卡住数）

- [expected_waiting] 板行 3293 #3293（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3325 #3325（owner bai11）not_before 未到，下游 0 行预期等待，not_before=1797345000，下游 无（owner bai11）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3482 #3482 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797416979（超 24h 未关再报），下游 #1497、#1503、#1891、#2405、#2406、#2651、#2705、#2761、#3392（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
