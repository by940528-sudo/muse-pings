# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 16:33 JST（epoch 1797147230）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：221（used 99→320，remaining 4680）
- 卡住 1 项（ready_unclaimed×1）

## 卡住 1 项

- [ready_unclaimed] 板行 1497 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁

## 预期等待 2 项（不计卡住数）

- [expected_waiting] 板行 1786 #1786（owner pool）not_before 未到，下游 7 行预期等待，not_before=1797373860，下游 #1480、#1482、#1483、#1490、#1491、#1500、#1621（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 2045 #2045（owner pool）not_before 未到，下游 0 行预期等待，not_before=1797755400，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
