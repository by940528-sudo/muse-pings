# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 20:50 JST（epoch 1797767444）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 290→295，remaining 4705）
- 卡住 16 项（board_gh_conflict×10、held_only_issue×1、stale_unblocked×5）

## 卡住 16 项

- [stale_unblocked] 板行 5366 （ops#692）#5366（owner bai3）无未满足前置，静默起算=1797760861（max(updated=1797760861, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai3）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5367 （ops#692）#5367（owner bai4）无未满足前置，静默起算=1797760868（max(updated=1797760868, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai4）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5370 （ops#692）#5370（owner bai6）无未满足前置，静默起算=1797760881（max(updated=1797760881, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai6）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5373 （ops#692）#5373（owner bai15）无未满足前置，静默起算=1797760903（max(updated=1797760903, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai15）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [stale_unblocked] 板行 5381 （ops#692）#5381（owner bai15）无未满足前置，静默起算=1797761442（max(updated=1797761442, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai15）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [board_gh_conflict] 板行 5360 （ops#692）ops#692 已关闭但行 #5360 未 done（owner bai14）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5365 （ops#692）ops#692 已关闭但行 #5365 未 done（owner bai9）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5366 （ops#692）ops#692 已关闭但行 #5366 未 done（owner bai3）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5367 （ops#692）ops#692 已关闭但行 #5367 未 done（owner bai4）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5368 （ops#692）ops#692 已关闭但行 #5368 未 done（owner bai5）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5370 （ops#692）ops#692 已关闭但行 #5370 未 done（owner bai6）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5371 （ops#692）ops#692 已关闭但行 #5371 未 done（owner bai8）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5373 （ops#692）ops#692 已关闭但行 #5373 未 done（owner bai15）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5381 （ops#692）ops#692 已关闭但行 #5381 未 done（owner bai15）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5429 （ops#692）ops#692 已关闭但行 #5429 未 done（owner bai10）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [held_only_issue] 板行 5444 （ops#707）ops#707 实质行已有 1 行终结、剩余活行 #5444 全为 /hold 暂停且超 1.5 小时，单仍 open 无人被提醒「[bai2] 薄壳个人补办收口：装薄壳、定时实跑落戳与演练证据回 ops#692」（owner pool）
  - 建议：认领处置：核关闭条件与关联 PR 合入证据，证据齐即关单并把 held 复测行 done/取消（复测独立成行/成单、坏了走事故落单重开，关单不许挂未来时间窗，ops#526 禁等待期）；确等事件（非日历）就 gate 挂 blocked_by 写明等谁与到期动作并 /ready 解除 hold；禁止续 /hold 无限挂起销账（by940528-sudo/muse-ops#571）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
