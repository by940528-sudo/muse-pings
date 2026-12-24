# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 02:26 JST（epoch 1798133189）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 766→774，remaining 4226）
- 卡住 2 项（owner_silent×2）
- GitHub 侧 4 处读不到（unknown 不当干净）

## 卡住 2 项

- [owner_silent] 板行 9466 （ops#1000）bai5（owner bai5）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [owner_silent] 板行 9491 （ops#1003）bai5（owner bai5）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）

## 读不到（不当干净）

- 4 个 ref 的 GitHub 状态读不到
- ops#1010：issues/1010 HTTP 404: by940528-sudo/muse-ops#1010 不在 world facts（generated_at=1798133032）
- ops#1011：issues/1011 HTTP 404: by940528-sudo/muse-ops#1011 不在 world facts（generated_at=1798133032）
- ops#1012：issues/1012 HTTP 404: by940528-sudo/muse-ops#1012 不在 world facts（generated_at=1798133032）
- ops#1013：issues/1013 HTTP 404: by940528-sudo/muse-ops#1013 不在 world facts（generated_at=1798133032）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：未核销整跳 1 次/24h，已核销 5 次（核销行 #9495），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
