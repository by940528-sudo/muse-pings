# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-14 09:20 JST（epoch 1797207626）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：218（used 1381→1599，remaining 3401）
- 卡住 8 项（blocker_idle×2、board_gh_conflict×2、pr_no_review_row×3、ready_unclaimed×1）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 8 项

- [blocker_idle] 板行 2291 #2291（owner bai9）等 #2654（owner pool，ready）已 85 分钟，#2654 自 updated 起静默 90 分钟；下游共 4 行受影响（#2184、#2186、#2187、#2291）（owner pool）
  - 建议：催 pool 推进或收口 #2654（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2305 #2305（owner pool）等 #2332（owner pool，ready）已 292 分钟，#2332 自 updated 起静默 86 分钟；下游共 2 行受影响（#2077、#2305）（owner pool）
  - 建议：催 pool 推进或收口 #2332（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 2332 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [pr_no_review_row] （trpg#384）trpg#384 无待审行（PR 开着没人审）（owner pool）
  - 建议：文员对账应已补行；仍缺则手工落待审行（kind=review、ref 指向该 PR）
- [pr_no_review_row] （btc#24）btc#24 无待审行（PR 开着没人审）（owner pool）
  - 建议：文员对账应已补行；仍缺则手工落待审行（kind=review、ref 指向该 PR）
- [pr_no_review_row] （math#60）math#60 无待审行（PR 开着没人审）（owner pool）
  - 建议：文员对账应已补行；仍缺则手工落待审行（kind=review、ref 指向该 PR）
- [board_gh_conflict] 板行 2638 （ops#444）ops#444 已合入但行 #2638 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [board_gh_conflict] 板行 2671 （ops#297）ops#297 已关闭但行 #2671 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 预期等待 1 项（不计卡住数）

- [expected_waiting] 板行 2561 #2561（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#443 关闭条件明定：影子期全窗口至 2027-01-01＋额度重置后首周复测，事件驱动非纯等待），not_before=1798729200，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

## 读不到（不当干净）

- 跨仓快照失败的仓：['muse-pings']

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
