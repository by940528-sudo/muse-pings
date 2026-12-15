# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-16 06:55 JST（epoch 1797371724）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：50（used 170→220，remaining 4780）
- 卡住 2 项（stale_unblocked×2）

## 卡住 2 项

- [stale_unblocked] 板行 3590 #3590（owner bai9）无未满足前置，updated=1797355619 起超 3 小时未动（owner bai9）
  - 建议：认领推进或指派接手人并落行；确在等事就 gate 挂blocked_by/not_before 写明等谁、到期动作；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 3591 #3591（owner bai9）无未满足前置，updated=1797355638 起超 3 小时未动（owner bai9）
  - 建议：认领推进或指派接手人并落行；确在等事就 gate 挂blocked_by/not_before 写明等谁、到期动作；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）

## 预期等待 3 项（不计卡住数）

- [expected_waiting] 板行 3293 #3293（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3324 #3324（owner bai3）not_before 未到，下游 0 行预期等待（用户批准长等，出处 板行3324到期动作明定72h观测窗满2026-12-18 05:50 JST后终验(by940528-sudo/muse-pings#155合入2026-12-14T20:50:11Z+72h),事件驱动非纯等待,先例板行3293;interim评论7747568999），not_before=1797540600，下游 无（owner bai3）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3596 #3596 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797442973（超 24h 未关再报），下游 #1497、#1503、#1891、#2405、#2406、#2651、#2705、#2761、#3392（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
