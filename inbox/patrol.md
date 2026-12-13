# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 14:28 JST（epoch 1797139719）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗：unknown（跨 rate_limit reset 窗口）
- 卡住 1 项（ready_unclaimed×1）

## 卡住 1 项

- [ready_unclaimed] 板行 1755 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁

## 预期等待 1 项（不计卡住数）

- [expected_waiting] 板行 1786 #1786（owner pool）not_before 未到，下游 17 行预期等待，not_before=1797373860，下游 #1480、#1482、#1483、#1485、#1487、#1490、#1491、#1493、#1495、#1496、#1497、#1499、#1500、#1501、#1503、#1621、#1891（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
