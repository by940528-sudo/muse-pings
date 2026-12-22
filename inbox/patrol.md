# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-22 21:00 JST（epoch 1797940850）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：7（used 1061→1068，remaining 3932）
- 卡住 2 项（blocker_idle×1、ready_unclaimed×1）

## 卡住 2 项

- [blocker_idle] 板行 8082 #8082（owner bai9）等 #8123（owner bai0，ready）已 81 分钟，#8123 自 updated 起静默 83 分钟（owner bai0）
  - 建议：催 bai0 推进或收口 #8123（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 8088 （ops#884）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai5）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai1：未核销整跳 3 次/24h，最近间隔 29.4min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai11：未核销整跳 2 次/24h，已核销 4 次（核销行 #7592），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai9：未核销整跳 1 次/24h，已核销 2 次（核销行 #7102），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
