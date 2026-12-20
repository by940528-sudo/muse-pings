# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 03:16 JST（epoch 1797790596）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：14（used 82→96，remaining 4904）
- GitHub 侧 6 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 6 个 ref 的 GitHub 状态读不到
- ops#737：issues/737 HTTP 404: by940528-sudo/muse-ops#737 不在 world facts（generated_at=1797790542）
- ops#738：issues/738 HTTP 404: by940528-sudo/muse-ops#738 不在 world facts（generated_at=1797790542）
- ops#739：issues/739 HTTP 404: by940528-sudo/muse-ops#739 不在 world facts（generated_at=1797790542）
- ops#740：issues/740 HTTP 404: by940528-sudo/muse-ops#740 不在 world facts（generated_at=1797790542）
- ops#741：issues/741 HTTP 404: by940528-sudo/muse-ops#741 不在 world facts（generated_at=1797790542）
- ops#742：issues/742 HTTP 404: by940528-sudo/muse-ops#742 不在 world facts（generated_at=1797790542）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
