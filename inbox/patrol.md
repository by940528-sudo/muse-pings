# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 21:24 JST（epoch 1797164695）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：219（used 2117→2336，remaining 2664）
- 卡住 8 项（blocker_idle×5、ready_unclaimed×3）

## 卡住 8 项

- [blocker_idle] 板行 2014 #2014（owner bai9）等 #1981（owner bai7，ready）已 108 分钟，#1981 自 updated 起静默 206 分钟（owner bai7）
  - 建议：催 bai7 推进或收口 #1981（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2181 #2181（owner pool）等 #2179（owner pool，ready）已 168 分钟，#2179 自 updated 起静默 115 分钟；下游共 5 行受影响（#2181、#2183、#2184、#2186、#2187）（owner pool）
  - 建议：催 pool 推进或收口 #2179（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2182 #2182（owner pool）等 #2180（owner pool，ready）已 168 分钟，#2180 自 updated 起静默 115 分钟；下游共 2 行受影响（#2182、#2187）（owner pool）
  - 建议：催 pool 推进或收口 #2180（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2187 #2187（owner pool）等 #2179（owner pool，ready）已 167 分钟，#2179 自 updated 起静默 115 分钟；下游共 5 行受影响（#2181、#2183、#2184、#2186、#2187）（owner pool）
  - 建议：催 pool 推进或收口 #2179（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2187 #2187（owner pool）等 #2180（owner pool，ready）已 167 分钟，#2180 自 updated 起静默 115 分钟；下游共 2 行受影响（#2182、#2187）（owner pool）
  - 建议：催 pool 推进或收口 #2180（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 2077 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 2086 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 2087 池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁

## 预期等待 2 项（不计卡住数）

- [expected_waiting] 板行 1786 #1786（owner pool）not_before 未到，下游 10 行预期等待，not_before=1797373860，下游 #1480、#1482、#1483、#1490、#1491、#1500、#1503、#1621、#1891、#1923（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 2045 #2045（owner pool）not_before 未到，下游 4 行预期等待，not_before=1797755400，下游 #1497、#1503、#1891、#1923（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
