# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 21:01 JST（epoch 1797768081）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：9（used 400→409，remaining 4591）
- 卡住 12 项（board_gh_conflict×9、stale_unblocked×3）
- GitHub 侧 1 处读不到（unknown 不当干净）

## 卡住 12 项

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

## 读不到（不当干净）

- 1 个 ref 的 GitHub 状态读不到
- ops#709：issues/709 HTTP 404: by940528-sudo/muse-ops#709 不在 world facts（generated_at=1797767841）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
