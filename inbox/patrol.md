# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 07:47 JST（epoch 1797115665）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：142（used 1463→1605，remaining 3395）
- 卡住 35 项（blocker_idle×27、board_gh_conflict×1、dangling_block×1、ready_unclaimed×6）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 35 项

- [blocker_idle] 板行 1474 #1474（owner pool）等 #1470（owner pool，ready）已 296 分钟，#1470 自 updated 起静默 297 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1470（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1480 #1480（owner pool）等 #1479（owner pool，ready）已 296 分钟，#1479 自 updated 起静默 95 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1479（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1482 #1482（owner pool）等 #1480（owner pool，ready）已 296 分钟，#1480 自 updated 起静默 296 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1480（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1483 #1483（owner pool）等 #1480（owner pool，ready）已 296 分钟，#1480 自 updated 起静默 296 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1480（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1483 #1483（owner pool）等 #1482（owner pool，ready）已 296 分钟，#1482 自 updated 起静默 296 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1482（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1485 #1485（owner pool）等 #1479（owner pool，ready）已 295 分钟，#1479 自 updated 起静默 95 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1479（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1487 #1487（owner pool）等 #1485（owner pool，ready）已 295 分钟，#1485 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1485（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1490 #1490（owner pool）等 #1483（owner pool，ready）已 295 分钟，#1483 自 updated 起静默 296 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1483（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1491 #1491（owner pool）等 #1487（owner pool，ready）已 295 分钟，#1487 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1487（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1491 #1491（owner pool）等 #1490（owner pool，ready）已 295 分钟，#1490 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1490（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1493 #1493（owner pool）等 #1479（owner pool，ready）已 295 分钟，#1479 自 updated 起静默 95 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1479（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1495 #1495（owner pool）等 #1493（owner pool，ready）已 295 分钟，#1493 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1493（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1496 #1496（owner pool）等 #1493（owner pool，ready）已 295 分钟，#1493 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1493（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1497 #1497（owner pool）等 #1495（owner pool，ready）已 295 分钟，#1495 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1495（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1497 #1497（owner pool）等 #1496（owner pool，ready）已 295 分钟，#1496 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1496（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1499 #1499（owner pool）等 #1479（owner pool，ready）已 294 分钟，#1479 自 updated 起静默 95 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1479（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1500 #1500（owner pool）等 #1491（owner pool，ready）已 294 分钟，#1491 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1491（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1501 #1501（owner pool）等 #1499（owner pool，ready）已 294 分钟，#1499 自 updated 起静默 294 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1499（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1499（owner pool，ready）已 294 分钟，#1499 自 updated 起静默 294 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1499（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1500（owner pool，ready）已 294 分钟，#1500 自 updated 起静默 294 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1500（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1501（owner pool，ready）已 294 分钟，#1501 自 updated 起静默 294 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1501（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1497（owner pool，ready）已 294 分钟，#1497 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1497（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1519 #1519（owner bai1）等 #1468（owner pool，ready）已 274 分钟，#1468 自 updated 起静默 136 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1468（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1490（owner pool，ready）已 152 分钟，#1490 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1490（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1495（owner pool，ready）已 152 分钟，#1495 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1495（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1496（owner pool，ready）已 152 分钟，#1496 自 updated 起静默 295 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1496（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1503（owner pool，ready）已 152 分钟，#1503 自 updated 起静默 294 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1503（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 1335 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1341 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1416 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1468 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1470 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1479 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [dangling_block] 板行 1548 不存在的行 #1546（owner bai7）
  - 建议：核对 blocked_by 是否笔误；目标行已归档误删则补行或解门控
- [board_gh_conflict] 板行 1724 （pings#81）pings#81 已合入但行 #1724 未 done（owner bai2）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
