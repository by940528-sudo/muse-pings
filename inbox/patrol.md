# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-16 15:29 JST（epoch 1797402586）
- 结论：空，无卡住项
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：71（used 556→627，remaining 4373）

## 预期等待 5 项（不计卡住数）

- [expected_waiting] 板行 3293 #3293（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3319 #3319（owner bai3）not_before 未到，下游 0 行预期等待，not_before=1797407700，下游 无（owner bai3）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3324 #3324（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 板行3324到期动作明定72h观测窗满2026-12-18 05:50 JST后终验(by940528-sudo/muse-pings#155合入2026-12-14T20:50:11Z+72h),事件驱动非纯等待,先例板行3293;interim评论7747568999），not_before=1797540600，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3596 #3596 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797442973（超 24h 未关再报），下游 #1497、#1891、#2406、#2651、#2705、#2761、#3392（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 3665 #3665（owner bai0）not_before 未到，下游 0 行预期等待，not_before=1797407700，下游 无（owner bai0）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
