# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 00:18 JST（epoch 1797779908）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 53→54，remaining 4946）
- GitHub 侧 5 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 5 个 ref 的 GitHub 状态读不到
- ops#711：issues/711 HTTP 404: by940528-sudo/muse-ops#711 不在 world facts（generated_at=1797779493）
- ops#712：issues/712 HTTP 404: by940528-sudo/muse-ops#712 不在 world facts（generated_at=1797779493）
- ops#713：issues/713 HTTP 404: by940528-sudo/muse-ops#713 不在 world facts（generated_at=1797779493）
- ops#714：issues/714 HTTP 404: by940528-sudo/muse-ops#714 不在 world facts（generated_at=1797779493）
- ops#715：issues/715 HTTP 404: by940528-sudo/muse-ops#715 不在 world facts（generated_at=1797779493）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
