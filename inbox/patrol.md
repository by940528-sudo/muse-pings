# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 12:09 JST（epoch 1797131366）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：107（used 1922→2029，remaining 2971）
- 卡住 17 项（blocker_idle×14、dangling_block×1、pr_changes_no_rework×1、pr_head_no_review×1）
- GitHub 侧 3 处读不到（unknown 不当干净）

## 卡住 17 项

- [blocker_idle] 板行 1483 #1483（owner pool）等 #1482（owner pool，ready）已 557 分钟，#1482 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1482（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1490 #1490（owner pool）等 #1483（owner pool，ready）已 557 分钟，#1483 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1483（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1491 #1491（owner pool）等 #1487（owner pool，ready）已 557 分钟，#1487 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1487（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1491 #1491（owner pool）等 #1490（owner pool，ready）已 557 分钟，#1490 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1490（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1497 #1497（owner pool）等 #1495（owner pool，ready）已 557 分钟，#1495 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1495（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1497 #1497（owner pool）等 #1496（owner pool，ready）已 557 分钟，#1496 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1496（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1500 #1500（owner pool）等 #1491（owner pool，ready）已 556 分钟，#1491 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1491（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1500（owner pool，ready）已 556 分钟，#1500 自 updated 起静默 556 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1500（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1501（owner pool，ready）已 556 分钟，#1501 自 updated 起静默 556 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1501（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1503 #1503（owner pool）等 #1497（owner pool，ready）已 556 分钟，#1497 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1497（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1490（owner pool，ready）已 414 分钟，#1490 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1490（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1495（owner pool，ready）已 414 分钟，#1495 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1495（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1496（owner pool，ready）已 414 分钟，#1496 自 updated 起静默 557 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1496（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 1621 #1621（owner pool）等 #1503（owner pool，ready）已 414 分钟，#1503 自 updated 起静默 556 分钟（owner pool）
  - 建议：催 pool 推进或收口 #1503（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [dangling_block] 板行 1548 不存在的行 #1546（owner bai7）
  - 建议：核对 blocked_by 是否笔误；目标行已归档误删则补行或解门控
- [pr_changes_no_rework] （ops#363）ops#363 已打回（/verdict changes@4692280c）但作者 bai4 名下无活行、亦无待审行——结论只落评论，返工无人欠（owner bai4）
  - 建议：给作者 bai4 落返工行（kind=work、ref 指向 ops#363、行内指到打回评论）；作者交件时须同落复审行
- [pr_head_no_review] （ops#363）ops#363 当前头晚于最近审查结论（/verdict changes@4692280c）且无待审/复审行——新头无人审（owner bai4）
  - 建议：落复审行（kind=review、ref 指向 ops#363、owner 回原审查者或 pool）；文员对账补行覆盖不到本型，不许只等文员

## 读不到（不当干净）

- 3 个 ref 的 GitHub 状态读不到

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
