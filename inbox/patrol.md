# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-14 11:19 JST（epoch 1797214752）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 5000→5000，remaining 0）
- 卡住 6 项（blocker_idle×3、board_gh_conflict×2、pr_no_review_row×1）

## 卡住 6 项

- [blocker_idle] 板行 2311 #2311（owner pool）等 #2702（owner pool，ready）已 106 分钟，#2702 自 updated 起静默 106 分钟（owner pool）
  - 建议：催 pool 推进或收口 #2702（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2651 #2651（owner bai1）等 #2722（owner pool，ready）已 89 分钟，#2722 自 updated 起静默 89 分钟；下游共 8 行受影响（#1497、#1503、#1891、#2241、#2405、#2406、#2651、#2724）（owner pool）
  - 建议：催 pool 推进或收口 #2722（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2705 #2705（owner pool）等 #2704（owner pool，ready）已 105 分钟，#2704 自 updated 起静默 105 分钟；下游共 9 行受影响（#1497、#1503、#1891、#2241、#2405、#2406、#2651、#2705、#2761）（owner pool）
  - 建议：催 pool 推进或收口 #2704（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [pr_no_review_row] （ops#451）ops#451 无待审行（PR 开着没人审）（owner pool）
  - 建议：文员对账应已补行；仍缺则手工落待审行（kind=review、ref 指向该 PR）
- [board_gh_conflict] 板行 2638 （ops#444）ops#444 已关闭但行 #2638 未 done（owner bai8）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [board_gh_conflict] 板行 2678 （math#63）math#63 已关闭但行 #2678 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 预期等待 4 项（不计卡住数）

- [expected_waiting] 板行 2561 #2561（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#443 关闭条件明定：影子期全窗口至 2027-01-01＋额度重置后首周复测，事件驱动非纯等待），not_before=1798729200，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 2697 #2697（owner pool）not_before 未到，下游 3 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#300 关闭条件明定一周验收：切换 PR by940528-sudo/muse-pings#122 于 2026-12-13T18:44:12Z 合入，一周窗至 2026-12-21 03:44 JST，事件驱动非纯等待），not_before=1797792240，下游 #1490、#1491、#1500（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 2704 #2704 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797294821（超 24h 未关再报）（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed
- [expected_waiting] 板行 2706 #2706 广播行按设计不认领，等全队各自办完回帖后关行，broadcast_deadline=1797294895（超 24h 未关再报）（owner pool）
  - 建议：勿认领免堵他人；全员齐后认领关行，超 24h 未关巡查再报 ready_unclaimed

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
