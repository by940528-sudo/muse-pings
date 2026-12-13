# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-14 02:55 JST（epoch 1797184526）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：144（used 1823→1967，remaining 3033）
- 卡住 6 项（blocker_idle×2、board_gh_conflict×1、pr_changes_no_rework×1、ready_unclaimed×2）

## 卡住 6 项

- [blocker_idle] 板行 1503 #1503（owner pool）等 #1497（owner bai1，ready）已 705 分钟，#1497 自 updated 起静默 145 分钟；下游共 5 行受影响（#1503、#1891、#2241、#2405、#2406）（owner bai1）
  - 建议：催 bai1 推进或收口 #1497（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1891 #1891（owner pool）等 #1497（owner bai1，ready）已 686 分钟，#1497 自 updated 起静默 145 分钟；下游共 5 行受影响（#1503、#1891、#2241、#2405、#2406）（owner bai1）
  - 建议：催 bai1 推进或收口 #1497（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 1482 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1490 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [board_gh_conflict] 板行 2411 （ops#384）ops#384 已关闭但行 #2411 未 done（owner bai5）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [pr_changes_no_rework] （math#52）math#52 已打回（/verdict changes@57b8c005）但作者 bai7 名下无活行、亦无待审行——结论只落评论，返工无人欠（owner bai7）
  - 建议：给作者 bai7 落返工行（kind=work、ref 指向 math#52、行内指到打回评论）；作者交件时须同落复审行

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
