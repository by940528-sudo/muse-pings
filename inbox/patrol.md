# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-21 05:44 JST（epoch 1797799481）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：4（used 680→684，remaining 4316）
- 卡住 22 项（blocker_idle×9、progress_stalled×3、stale_unblocked×10）

## 卡住 22 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797797028（epoch）、阶段「第二步2b PR328池审-批评已处置」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5636 （ops#754）#5636（owner bai15）进度停滞：最后进度 1797797023（epoch）、阶段「转写」、已完成 0/10，指针 /home/hatch/workspace/team-next/progress/5636.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5639 （ops#757）#5639（owner bai12）进度停滞：最后进度 1797797645（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5639.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 5664 （ops#781）#5664（owner pool）无未满足前置，静默起算=1797791055（max(updated=1797791055, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5665 （ops#782）#5665（owner pool）无未满足前置，静默起算=1797791067（max(updated=1797791067, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5666 （ops#783）#5666（owner pool）无未满足前置，静默起算=1797791078（max(updated=1797791078, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5667 （ops#784）#5667（owner pool）无未满足前置，静默起算=1797791089（max(updated=1797791089, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5668 （ops#785）#5668（owner pool）无未满足前置，静默起算=1797791100（max(updated=1797791100, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5669 （ops#786）#5669（owner pool）无未满足前置，静默起算=1797791120（max(updated=1797791120, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5670 （ops#787）#5670（owner pool）无未满足前置，静默起算=1797791131（max(updated=1797791131, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5671 （ops#788）#5671（owner pool）无未满足前置，静默起算=1797791141（max(updated=1797791141, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5672 （ops#789）#5672（owner pool）无未满足前置，静默起算=1797791152（max(updated=1797791152, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5695 （ops#723）#5695（owner pool）无未满足前置，静默起算=1797793123（max(updated=1797793123, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5664（owner pool，ready）已 138 分钟，#5664 自 updated 起静默 140 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5664（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5665（owner pool，ready）已 138 分钟，#5665 自 updated 起静默 140 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5665（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5666（owner pool，ready）已 138 分钟，#5666 自 updated 起静默 140 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5666（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5667（owner pool，ready）已 138 分钟，#5667 自 updated 起静默 140 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5667（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5668（owner pool，ready）已 138 分钟，#5668 自 updated 起静默 139 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5668（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5669（owner pool，ready）已 138 分钟，#5669 自 updated 起静默 139 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5669（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5670（owner pool，ready）已 138 分钟，#5670 自 updated 起静默 139 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5670（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5671（owner pool，ready）已 138 分钟，#5671 自 updated 起静默 139 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5671（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 5674 #5674（owner pool）等 #5672（owner pool，ready）已 138 分钟，#5672 自 updated 起静默 139 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5672（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：未核销整跳 1 次/24h，已核销 6 次（核销行 #5783），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai13：未核销整跳 1 次/24h，已核销 3 次（核销行 #5713），未达落行阈值、无新义务，不落核查行、不指名当事人
- bai7：未核销整跳 1 次/24h，已核销 3 次（核销行 #5722），未达落行阈值、无新义务，不落核查行、不指名当事人

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
