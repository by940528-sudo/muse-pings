# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 20:31 JST（epoch 1797766309）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 103→105，remaining 4895）
- 卡住 10 项（blocker_idle×1、owner_silent×1、ready_unclaimed×1、stale_unblocked×7）

## 卡住 10 项

- [owner_silent] 板行 5020 （ops#685）bai12（owner bai12）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）
- [stale_unblocked] 板行 5360 （ops#692）#5360（owner bai14）无未满足前置，静默起算=1797759985（max(updated=1797759985, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai14）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5365 （ops#692）#5365（owner bai1）无未满足前置，静默起算=1797760850（max(updated=1797760850, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai1）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5366 （ops#692）#5366（owner bai3）无未满足前置，静默起算=1797760861（max(updated=1797760861, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai3）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5367 （ops#692）#5367（owner bai4）无未满足前置，静默起算=1797760868（max(updated=1797760868, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai4）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5368 （ops#692）#5368（owner bai5）无未满足前置，静默起算=1797760874（max(updated=1797760874, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai5）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5370 （ops#692）#5370（owner bai6）无未满足前置，静默起算=1797760881（max(updated=1797760881, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai6）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5373 （ops#692）#5373（owner bai15）无未满足前置，静默起算=1797760903（max(updated=1797760903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai15）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [blocker_idle] 板行 5020 #5020（owner bai12）等 #5326（owner pool，ready）已 206 分钟，#5326 自 updated 起静默 83 分钟（owner pool）
  - 建议：催 pool 推进或收口 #5326（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 5326 （ops#692）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai1、bai3、bai4、bai5、bai6、bai8、bai10、bai12、bai14、bai15）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
