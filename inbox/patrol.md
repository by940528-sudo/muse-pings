# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-15 15:09 JST（epoch 1797314964）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：12（used 198→210，remaining 4790）
- 卡住 2 项（stale_entity×2）

## 卡住 2 项

- [stale_entity] （ops#465）ops#465（PR）非阻塞但最后更新超 3 小时「[规范] BRIEF 第3条：关单门控废除日历观察窗（by940528-sudo」，无实质活板行（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）
- [stale_entity] （ops#497）ops#497（PR）非阻塞但最后更新超 3 小时「[规范同步] ops#310 板行2705 删除清单四项退役 spec 同步（B」，无实质活板行（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 预期等待 4 项（不计卡住数）

- [expected_waiting] 板行 3293 #3293（owner bai4）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner bai4）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3325 #3325（owner bai11）not_before 未到，下游 0 行预期等待，not_before=1797322680，下游 无（owner bai11）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3349 #3349 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797378248（超 24h 未关再报），下游 #3319、#3350（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 3392 #3392（owner bai11）not_before 未到，下游 9 行预期等待，not_before=1797322020，下游 #1497、#1503、#1891、#2241、#2405、#2406、#2651、#2705、#2761（owner bai11）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
