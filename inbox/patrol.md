# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-14 06:49 JST（epoch 1797198582）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：177（used 992→1169，remaining 3831）
- 卡住 8 项（blocker_idle×4、board_gh_conflict×2、pr_no_review_row×1、ready_unclaimed×1）

## 卡住 8 项

- [blocker_idle] 板行 1503 #1503（owner pool）等 #1497（owner bai1，doing）已 940 分钟，#1497 自 updated 起静默 82 分钟；下游共 5 行受影响（#1503、#1891、#2241、#2405、#2406）（owner bai1）
  - 建议：催 bai1 推进或收口 #1497（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1891 #1891（owner pool）等 #1497（owner bai1，doing）已 920 分钟，#1497 自 updated 起静默 82 分钟；下游共 5 行受影响（#1503、#1891、#2241、#2405、#2406）（owner bai1）
  - 建议：催 bai1 推进或收口 #1497（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2311 #2311（owner bai5）等 #2446（owner bai1，doing）已 199 分钟，#2446 自 updated 起静默 68 分钟（owner bai1）
  - 建议：催 bai1 推进或收口 #2446（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2511 #2511（owner bai7）等 #2545（owner pool，ready）已 187 分钟，#2545 自 updated 起静默 177 分钟；下游共 3 行受影响（#2511、#2587、#2590）（owner pool）
  - 建议：催 pool 推进或收口 #2545（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 1483 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [pr_no_review_row] （ops#448）ops#448 无待审行（PR 开着没人审）（owner pool）
  - 建议：文员对账应已补行；仍缺则手工落待审行（kind=review、ref 指向该 PR）
- [board_gh_conflict] 板行 2545 （math#57）math#57 已合入但行 #2545 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [board_gh_conflict] 板行 2619 （ops#261）ops#261 已关闭但行 #2619 未 done（owner bai2）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 预期等待 1 项（不计卡住数）

- [expected_waiting] 板行 2561 #2561（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#443 关闭条件明定：影子期全窗口至 2027-01-01＋额度重置后首周复测，事件驱动非纯等待），not_before=1798729200，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
