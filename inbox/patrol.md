# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-25 04:47 JST（epoch 1798141625）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 238→239，remaining 4761）
- 卡住 6 项（blocker_idle×2、progress_stalled×1、stale_unblocked×3）

## 卡住 6 项

- [progress_stalled] 板行 9449 （ops#997）#9449（owner bai17）进度停滞：最后进度 1798139655（epoch）、阶段「04时轮完成-值班续航」、已完成 5/7，指针 /home/hatch/workspace/team-next/progress/9449.json（owner bai17）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续；租约判读 stale 后 claim --takeover 接管收口，派单保护期内只催 progress/落指名行（ops#969），不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 9513 （ops#1003）#9513（owner bai0）无未满足前置，静默起算=1798129490（max(updated=1798129490, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9573 （ops#1009）#9573（owner bai0）无未满足前置，静默起算=1798133639（max(updated=1798133639, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai0）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [stale_unblocked] 板行 9595 （ops#1000）#9595（owner bai5）无未满足前置，静默起算=1798134864（max(updated=1798134864, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai5）
  - 建议：认领归因＋修工具（出处见 rules.registry，不是催办）：归因到工具缺口层并登记 gap_category，修工具走池审落地；原单恢复更新不构成关行证据。禁止自动评论/刷 updated 销账
- [blocker_idle] 板行 9571 #9571（owner pool）等 #9573（owner bai0，ready）已 133 分钟，#9573 自 updated 起静默 133 分钟；下游共 2 行受影响（#9548、#9571）（owner bai0）
  - 建议：催 bai0 推进或收口 #9573（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 9625 #9625（owner pool）等 #9626（owner bai0，ready）已 71 分钟，#9626 自 updated 起静默 71 分钟；下游共 2 行受影响（#9548、#9625）（owner bai0）
  - 建议：催 bai0 推进或收口 #9626（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 久未更新归因计数

- stale_unblocked:bai0-queue-silent ×2
- stale_unblocked:named-owner-silent ×1
- 处置终点是修工具：归因行不因原单更新自动收尾，同类已归因在办只并入计数，修复后复发落新行引用上次。

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：未核销整跳 1 次/24h，已核销 5 次（核销行 #9495），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai4：未核销整跳 1 次/24h，已核销 3 次（核销行 #9387），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
