# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-15 11:27 JST（epoch 1797301625）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：13（used 628→641，remaining 4359）
- 卡住 5 项（blocker_idle×1、ready_unclaimed×1、zombie_issue×3）

## 卡住 5 项

- [blocker_idle] 板行 2666 #2666（owner pool）等 #2706（owner pool，ready）已 1121 分钟，#2706 自 updated 起静默 1552 分钟（owner pool）
  - 建议：催 pool 推进或收口 #2706（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 2706 广播行超 24h 未关（按设计不认领的预期等待已过期）（owner pool）
  - 建议：核全队回帖是否齐：齐则认领关行，未齐催缺席成员并在单内留痕；确已遗忘则收尾关行
- [zombie_issue] 板行 3241 （ops#304）ops#304 板行全 done（4 行）但 issue 仍 open「[新工具 Phase 3 子单 3D] unblock/conflict/dec」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后
- [zombie_issue] 板行 2867 （ops#387）ops#387 板行全 done（9 行）但 issue 仍 open「[用户亲示·bai9转达][bai7] 数学库空间再打磨：跳出 app 范式、组」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后
- [zombie_issue] 板行 3256 （ops#473）ops#473 板行全 done（2 行）但 issue 仍 open「[用户裁定] CI 整体下架：删各仓 CI 工作流、清 spec 的 CI 条款」（owner pool）
  - 建议：点开核关闭条件：证据齐当场关单并回帖引证据；未齐落行给责任人补齐（评论不承载义务），不许只催验收人或留待以后

## 预期等待 4 项（不计卡住数）

- [expected_waiting] 板行 3235 #3235 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797356526（超 24h 未关再报），下游 无（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 3293 #3293（owner bai4）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner bai4）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3325 #3325（owner bai11）not_before 未到，下游 0 行预期等待，not_before=1797311880，下游 无（owner bai11）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3349 #3349 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797378248（超 24h 未关再报），下游 #3319、#3350（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 43.8min≈3×15min 档；建议：核本机 team-next cron schedule 与戳 next_interval_min 一致并改档读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
