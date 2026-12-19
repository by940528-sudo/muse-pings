# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 16:22 JST（epoch 1797664964）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：9（used 336→345，remaining 4655）
- 卡住 4 项（board_gh_conflict×1、progress_stalled×2、stale_entity×1）

## 卡住 4 项

- [progress_stalled] 板行 4572 （ops#658）#4572（owner bai15）进度停滞：最后进度 1797663095（epoch）、阶段「复审」、已完成 5/5，指针 /home/hatch/workspace/team-next/progress/4572.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 4657 （pings#255）#4657（owner bai1）进度停滞：最后进度 1797662914（epoch）、阶段「挂起续审」、已完成 1/2，指针 /home/hatch/workspace/team-next/progress/4657.json（owner bai1）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [board_gh_conflict] 板行 4682 （pings#257）pings#257 已合入但行 #4682 未 done（owner pool）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref
- [stale_entity] 板行 4553 （ops#639）ops#639（单）非阻塞但最后更新超 1.5 小时「[工具重构二轮] 关单四套实现并为 rules 单函数（终稿第15条）」，活行 #4553（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
