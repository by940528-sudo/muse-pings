# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 06:12 JST（epoch 1798146771）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 228→230，remaining 4770）
- 卡住 3 项（blocker_idle×2、title_gate_mismatch×1）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 3 项

- [blocker_idle] 板行 9571 #9571（owner pool）等 #9573（owner bai0，ready）已 218 分钟，#9573 自 updated 起静默 219 分钟；下游共 2 行受影响（#9548、#9571）（owner bai0）
  - 建议：催 bai0 推进或收口 #9573（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9625 #9625（owner pool）等 #9626（owner bai0，ready）已 157 分钟，#9626 自 updated 起静默 157 分钟；下游共 2 行受影响（#9548、#9625）（owner bai0）
  - 建议：催 bai0 推进或收口 #9626（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [title_gate_mismatch] 板行 9595 （ops#1000）触发型标题（未触发不认领/押后/触发=/等外部事件）须带机读门控：blocked_by 挂触发条件对应行（无对应行先落触发行再挂），或 --hold 写明恢复责任人代号兜底；只有标题声明的行呈现为可认领（by940528-sudo/muse-ops#379 方案 C）（owner bai5）
  - 建议：按标题声明补机读门控（team gate 挂 blocked_by，或 /hold 写明恢复责任人），或确认标题声明已失效后落行说明并关行/取代换行改标题；结论登记 by940528-sudo/muse-ops#379

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- ops#1025：issues/1025 HTTP 404: by940528-sudo/muse-ops#1025 不在 world facts（generated_at=1798146611）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：未核销整跳 1 次/24h，已核销 5 次（核销行 #9495），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
