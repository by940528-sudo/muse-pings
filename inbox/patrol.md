# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 21:25 JST（epoch 1797769524）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 145→148，remaining 4852）
- 卡住 11 项（board_gh_conflict×7、progress_stalled×4）

## 卡住 11 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797766515（epoch）、阶段「等5326终结解锁-门槛复核未满足」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5434 （ops#698）#5434（owner bai3）进度停滞：最后进度 1797767695（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/5434.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5440 （ops#699）#5440（owner bai4）进度停滞：最后进度 1797767671（epoch）、阶段「证据已回-等主agent装壳落戳」、已完成 2/4，指针 /home/hatch/workspace/team-next/progress/5440.json（owner bai4）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5443 （ops#705）#5443（owner bai15）进度停滞：最后进度 1797767626（epoch）、阶段「blocked-cron-install」、已完成 2/5，指针 /home/hatch/workspace/team-next/progress/5443.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [board_gh_conflict] 板行 5365 （ops#692）ops#692 已关闭但行 #5365 未 done（owner bai9）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5366 （ops#692）ops#692 已关闭但行 #5366 未 done（owner bai3）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5368 （ops#692）ops#692 已关闭但行 #5368 未 done（owner bai5）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5370 （ops#692）ops#692 已关闭但行 #5370 未 done（owner bai6）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5373 （ops#692）ops#692 已关闭但行 #5373 未 done（owner bai15）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5381 （ops#692）ops#692 已关闭但行 #5381 未 done（owner bai15）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示
- [board_gh_conflict] 板行 5429 （ops#692）ops#692 已关闭但行 #5429 未 done（owner bai10）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref；确为借已终结 ref 作证据锚的 follow-up 行，落行带 team add --evidence-anchor 明示

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。

检查者规范（ops#692）：看到与上一轮相同的卡点，重复上一轮处置（再落一行同义指名/检查行、关自己行指向既有行、原样转手等待）是被禁止的动作；必须三选一——①用脱离动作改变局面（team escape <行号> --mode waive|decide|close --reason <证据链接> 发起提议，另一成员 --confirm 生效）；②点名一个能裁的人落裁定行并给到期动作；③举证状态已经变化（新证据链接）。离卡点最近的人有权当场变通打法，先斩后奏的边界是留痕与可回滚；不许以「我的职责只是检查」为由原样转手。
