# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-15 17:27 JST（epoch 1797323222）
- 结论：空，无卡住项
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：23（used 864→887，remaining 4113）

## 预期等待 2 项（不计卡住数）

- [expected_waiting] 板行 3293 #3293（owner pool）not_before 未到，下游 0 行预期等待（用户批准长等，出处 by940528-sudo/muse-ops#493 关闭条件明定14天观测窗(裁定B评论7712581977),起算2026-12-14至12-27共14页,末页2026-12-28产出后核对,事件驱动非纯等待），not_before=1798419600，下游 无（owner pool）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁
- [expected_waiting] 板行 3392 #3392（owner bai11）not_before 未到，下游 8 行预期等待，not_before=1797330360，下游 #1497、#1503、#1891、#2405、#2406、#2651、#2705、#2761（owner bai11）
  - 建议：到期未动再报；到期后池内认领根行推进，下游按 blocked_by 逐级解锁

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
