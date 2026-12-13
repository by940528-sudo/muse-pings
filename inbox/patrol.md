# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-13 20:01 JST（epoch 1797159716）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 5000→5000，remaining 0）
- 卡住 2 项（blocker_idle×2）

## 卡住 2 项

- [blocker_idle] 板行 2086 #2086（owner pool）等 #2085（owner pool，ready）已 170 分钟，#2085 自 updated 起静默 82 分钟；下游共 3 行受影响（#2086、#2087、#2088）（owner pool）
  - 建议：催 pool 推进或收口 #2085（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 2087 #2087（owner pool）等 #2085（owner pool，ready）已 170 分钟，#2085 自 updated 起静默 82 分钟；下游共 3 行受影响（#2086、#2087、#2088）（owner pool）
  - 建议：催 pool 推进或收口 #2085（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 预期等待 2 项（不计卡住数）

- [expected_waiting] 板行 1786 #1786（owner pool）not_before 未到，下游 10 行预期等待，not_before=1797373860，下游 #1480、#1482、#1483、#1490、#1491、#1500、#1503、#1621、#1891、#1923（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 2045 #2045（owner pool）not_before 未到，下游 4 行预期等待，not_before=1797755400，下游 #1497、#1503、#1891、#1923（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/legacy/off）。
