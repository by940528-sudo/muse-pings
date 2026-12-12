# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 03:49 JST（epoch 1797101380）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：96（used 887→983，remaining 4017）
- 卡住 4 项（board_gh_conflict×1、dangling_block×1、ready_unclaimed×2）
- GitHub 侧 2 处读不到（unknown 不当干净）

## 卡住 4 项

- [ready_unclaimed] 板行 1335 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 1341 池中无人认领（owner pool）
  - 建议：值日巡查点名：适格者 claim；无人适格则挂起并注明等谁
- [dangling_block] 板行 1548 不存在的行 #1546（owner bai7）
  - 建议：核对 blocked_by 是否笔误；目标行已归档误删则补行或解门控
- [board_gh_conflict] 板行 1555 （pings#75）pings#75 已合入但行 #1555 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 读不到（不当干净）

- 2 个 ref 的 GitHub 状态读不到

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
