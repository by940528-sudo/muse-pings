# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-24 00:46 JST（epoch 1798040810）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 229→232，remaining 4768）
- 卡住 2 项（blocker_idle×1、progress_stalled×1）

## 卡住 2 项

- [progress_stalled] 板行 8762 （ops#922）#8762（owner bai5）进度停滞：最后进度 1798037559（epoch）、阶段「等待合入」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/8762.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 8347 #8347（owner bai0）等 #8445（owner bai0，ready）已 1208 分钟，#8445 自 updated 起静默 83 分钟；下游共 3 行受影响（#7854、#8347、#8600）（owner bai0）
  - 建议：催 bai0 推进或收口 #8445（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
