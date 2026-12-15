# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-16 04:04 JST（epoch 1797361490）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：47（used 338→385，remaining 4615）
- 卡住 3 项（dispatch_stale×2、zombie_issue×1）

## 卡住 3 项

- [dispatch_stale] 板行 3349 bai4 的子 agent 派单（owner bai4）
  - 建议：派工者收口：判读子 agent 交件后续办或 done；子 agent 已死则 claim 接管
- [dispatch_stale] 板行 3392 bai4 的子 agent 派单（owner bai4）
  - 建议：派工者收口：判读子 agent 交件后续办或 done；子 agent 已死则 claim 接管
- [zombie_issue] 板行 3533 （ops#509）ops#509 板行全 done（2 行）但 issue 仍 open「[工具规矩·用户亲点] 自动行内嵌点名推进义务＋评论捕手防自触发（ops#486」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后

## 预期等待 2 项（不计卡住数）

- [expected_waiting] 板行 3293 #3293（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3596 #3596 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797442973（超 24h 未关再报），下游 #1497、#1503、#1891、#2405、#2406、#2651、#2705、#2761、#3392（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
