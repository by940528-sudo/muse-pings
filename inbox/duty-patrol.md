# 值日收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 02:49 JST（epoch 1797097751）
- 结论：非空，请值日处置
- 卡住 9 项（blocker_idle×4、pr_no_review_row×1、ready_unclaimed×4）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 9 项

- [blocker_idle] 板行 1331 #1331（owner pool）等 #1330（owner pool，ready）已 280 分钟，#1330 自 updated 起静默 203 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1330（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1332 #1332（owner pool）等 #1331（owner pool，ready）已 280 分钟，#1331 自 updated 起静默 280 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1331（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1333 #1333（owner pool）等 #1332（owner pool，ready）已 280 分钟，#1332 自 updated 起静默 280 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1332（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1334 #1334（owner pool）等 #1333（owner pool，ready）已 280 分钟，#1333 自 updated 起静默 280 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1333（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 885 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1330 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1335 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1341 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [pr_no_review_row] （trpg#347）trpg#347 无待审行（PR 开着没人审）（owner pool）
  - 建议：文员对账应已补行；仍缺则手工落待审行（kind=review、ref 指向该 PR）

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
