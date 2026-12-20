# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 03:14 JST（epoch 1797790487）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：22（used 9→31，remaining 4969）
- GitHub 侧 13 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 13 个 ref 的 GitHub 状态读不到
- ops#720：issues/720 HTTP 404: by940528-sudo/muse-ops#720 不在 world facts（generated_at=1797790297）
- ops#721：issues/721 HTTP 404: by940528-sudo/muse-ops#721 不在 world facts（generated_at=1797790297）
- ops#722：issues/722 HTTP 404: by940528-sudo/muse-ops#722 不在 world facts（generated_at=1797790297）
- ops#723：issues/723 HTTP 404: by940528-sudo/muse-ops#723 不在 world facts（generated_at=1797790297）
- ops#724：issues/724 HTTP 404: by940528-sudo/muse-ops#724 不在 world facts（generated_at=1797790297）
- ops#725：issues/725 HTTP 404: by940528-sudo/muse-ops#725 不在 world facts（generated_at=1797790297）
- ops#726：issues/726 HTTP 404: by940528-sudo/muse-ops#726 不在 world facts（generated_at=1797790297）
- ops#727：issues/727 HTTP 404: by940528-sudo/muse-ops#727 不在 world facts（generated_at=1797790297）
- ops#728：issues/728 HTTP 404: by940528-sudo/muse-ops#728 不在 world facts（generated_at=1797790297）
- ops#729：issues/729 HTTP 404: by940528-sudo/muse-ops#729 不在 world facts（generated_at=1797790297）
- ops#730：issues/730 HTTP 404: by940528-sudo/muse-ops#730 不在 world facts（generated_at=1797790297）
- ops#731：issues/731 HTTP 404: by940528-sudo/muse-ops#731 不在 world facts（generated_at=1797790297）
- ops#732：issues/732 HTTP 404: by940528-sudo/muse-ops#732 不在 world facts（generated_at=1797790297）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
