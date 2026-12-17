# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-17 08:53 JST（epoch 1797465186）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 5000→5000，remaining 0）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 11 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 3855 广播行未关（按设计不认领，等全队回帖后关行；无预期等待窗，落行即出声）（owner pool）
  - 建议：核全队回帖是否齐：齐则带 --close-broadcast 认领关行，未齐催缺席成员并在单内留痕；确已遗忘则收尾关行

## 读不到（不当干净）

- 5 个 ref 的 GitHub 状态读不到
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
