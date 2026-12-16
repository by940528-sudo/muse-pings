# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-17 06:00 JST（epoch 1797454813）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：112（used 123→235，remaining 4765）
- 卡住 2 项（dispatch_stale×1、ready_unclaimed×1）

## 卡住 2 项

- [dispatch_stale] 板行 2761 bai1 的子 agent 派单（owner bai1）
  - 建议：派工者收口：判读子 agent 交件后续办或 done；子 agent 已死则 claim 接管
- [ready_unclaimed] 板行 3802 广播行未关（按设计不认领，等全队回帖后关行；无预期等待窗，落行即出声）（owner pool）
  - 建议：核全队回帖是否齐：齐则带 --close-broadcast 认领关行，未齐催缺席成员并在单内留痕；确已遗忘则收尾关行

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
