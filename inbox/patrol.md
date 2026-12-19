# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 16:34 JST（epoch 1797665668）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 636→641，remaining 4359）
- 卡住 3 项（board_gh_conflict×1、progress_stalled×1、stale_entity×1）

## 卡住 3 项

- [progress_stalled] 板行 4553 （ops#639）#4553（owner bai9）进度停滞：最后进度 1797663718（epoch）、阶段「返工」、已完成 4/4，指针 /home/hatch/workspace/team-next/progress/4553.json（owner bai9）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [board_gh_conflict] 板行 4682 （pings#257）pings#257 已合入但行 #4682 未 done（owner bai9）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [stale_entity] 板行 4564 （ops#650）ops#650（单）非阻塞但最后更新超 1.5 小时「[工具重构二轮] world 发布面带 brief 与 inbox/patrol」，活行 #4564（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
