# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 19:06 JST（epoch 1797761186）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 351→354，remaining 4646）
- 卡住 3 项（blocker_idle×1、progress_stalled×1、ready_unclaimed×1）

## 卡住 3 项

- [progress_stalled] 板行 5295 （ops#692）#5295（owner bai11）进度停滞：最后进度 1797759355（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5295.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 5020 #5020（owner bai12）等 #5326（owner pool，ready）已 121 分钟，#5326 自 updated 起静默 81 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5326（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 5326 （ops#692）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai5、bai6、bai8、bai10、bai12、bai14、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
