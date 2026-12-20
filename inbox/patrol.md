# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 04:46 JST（epoch 1797796008）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 511→512，remaining 4488）
- 卡住 45 项（blocker_idle×41、progress_stalled×4）

## 卡住 45 项

- [progress_stalled] 板行 5608 （ops#730）#5608（owner bai7）进度停滞：最后进度 1797793290（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5608.json（owner bai7）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5609 （ops#731）#5609（owner bai15）进度停滞：最后进度 1797794198（epoch）、阶段「开工读出处」、已完成 0/5，指针 /home/hatch/workspace/team-next/progress/5609.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5622 （ops#743）#5622（owner bai6）进度停滞：最后进度 1797794201（epoch）、阶段「受阻交父轮」、已完成 1/6，指针 /home/hatch/workspace/team-next/progress/5622.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5623 （ops#744）#5623（owner bai9）进度停滞：最后进度 1797794131（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5623.json（owner bai9）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5614（owner pool，ready）已 80 分钟，#5614 自 updated 起静默 88 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5614（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5631（owner pool，ready）已 80 分钟，#5631 自 updated 起静默 88 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5631（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5634（owner pool，ready）已 80 分钟，#5634 自 updated 起静默 88 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5634（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5635（owner pool，ready）已 80 分钟，#5635 自 updated 起静默 88 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5635（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5636（owner pool，ready）已 80 分钟，#5636 自 updated 起静默 88 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5636（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5637（owner pool，ready）已 80 分钟，#5637 自 updated 起静默 87 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5637（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5638（owner pool，ready）已 80 分钟，#5638 自 updated 起静默 87 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5638（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5639（owner pool，ready）已 80 分钟，#5639 自 updated 起静默 87 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5639（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5640（owner pool，ready）已 80 分钟，#5640 自 updated 起静默 87 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5640（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5641（owner pool，ready）已 80 分钟，#5641 自 updated 起静默 87 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5641（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5642（owner pool，ready）已 80 分钟，#5642 自 updated 起静默 86 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5642（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5643（owner pool，ready）已 80 分钟，#5643 自 updated 起静默 86 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5643（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5644（owner pool，ready）已 80 分钟，#5644 自 updated 起静默 86 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5644（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5645（owner pool，ready）已 80 分钟，#5645 自 updated 起静默 86 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5645（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5646（owner pool，ready）已 80 分钟，#5646 自 updated 起静默 86 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5646（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5647（owner pool，ready）已 80 分钟，#5647 自 updated 起静默 85 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5647（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5649（owner pool，ready）已 80 分钟，#5649 自 updated 起静默 85 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5649（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5650（owner pool，ready）已 80 分钟，#5650 自 updated 起静默 85 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5650（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5651（owner pool，ready）已 80 分钟，#5651 自 updated 起静默 85 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5651（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5652（owner pool，ready）已 80 分钟，#5652 自 updated 起静默 85 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5652（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5653（owner pool，ready）已 80 分钟，#5653 自 updated 起静默 84 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5653（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5654（owner pool，ready）已 80 分钟，#5654 自 updated 起静默 84 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5654（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5655（owner pool，ready）已 80 分钟，#5655 自 updated 起静默 84 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5655（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5656（owner pool，ready）已 80 分钟，#5656 自 updated 起静默 84 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5656（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5657（owner pool，ready）已 80 分钟，#5657 自 updated 起静默 84 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5657（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5658（owner pool，ready）已 80 分钟，#5658 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5658（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5659（owner pool，ready）已 80 分钟，#5659 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5659（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5660（owner pool，ready）已 80 分钟，#5660 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5660（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5661（owner pool，ready）已 80 分钟，#5661 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5661（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5662（owner pool，ready）已 80 分钟，#5662 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5662（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5663（owner pool，ready）已 80 分钟，#5663 自 updated 起静默 82 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5663（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5664（owner pool，ready）已 80 分钟，#5664 自 updated 起静默 82 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5664（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5665（owner pool，ready）已 80 分钟，#5665 自 updated 起静默 82 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5665（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5666（owner pool，ready）已 80 分钟，#5666 自 updated 起静默 82 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5666（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5667（owner pool，ready）已 80 分钟，#5667 自 updated 起静默 82 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5667（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5668（owner pool，ready）已 80 分钟，#5668 自 updated 起静默 82 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5668（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5669（owner pool，ready）已 80 分钟，#5669 自 updated 起静默 81 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5669（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5670（owner pool，ready）已 80 分钟，#5670 自 updated 起静默 81 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5670（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5671（owner pool，ready）已 80 分钟，#5671 自 updated 起静默 81 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5671（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5672（owner pool，ready）已 80 分钟，#5672 自 updated 起静默 81 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5672（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5673（owner pool，ready）已 80 分钟，#5673 自 updated 起静默 81 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5673（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 2 次/24h，已核销 3 次（核销行 #5593），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 0 次/24h，已核销 3 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 3 次/24h，最近间隔 30.7min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
