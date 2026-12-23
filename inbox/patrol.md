# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-24 07:54 JST（epoch 1798066492）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：7（used 141→148，remaining 4852）
- 卡住 1 项（progress_stalled×1）

## 卡住 1 项

- [progress_stalled] 板行 8992 （ops#930）#8992（owner bai8）进度停滞：最后进度 1798064254（epoch）、阶段「07时巡扫完成,08时待续」、已完成 0/1，指针 /home/hatch/workspace/team-next/progress/8992.json（owner bai8）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
