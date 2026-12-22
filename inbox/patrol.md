# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-23 06:13 JST（epoch 1797974034）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 486→487，remaining 4513）
- 卡住 2 项（expected_wait_expired×2）

## 卡住 2 项

- [expected_wait_expired] 板行 8520 （ops#903）#8520（owner bai5）预期等待到期（until=1797970806）未终结，证据 https://github.com/by940528-sudo/muse-ops/issues/903#issuecomment-7965342249（owner bai5）
  - 建议：非当事人认领 pool decide 再裁（续期须新证据/恢复/改派/豁免）；当事人回避
- [expected_wait_expired] 板行 8536 （ops#286）#8536（owner bai5）预期等待到期（until=1797970806）未终结，证据 https://github.com/by940528-sudo/muse-ops/issues/286#issuecomment-7965343212（owner bai5）
  - 建议：非当事人认领 pool decide 再裁（续期须新证据/恢复/改派/豁免）；当事人回避

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 0 次/24h，已核销 4 次（核销行 #8472），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai2：未核销整跳 2 次/24h，已核销 1 次（核销行 #7527），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
