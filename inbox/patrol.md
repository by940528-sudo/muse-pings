# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 00:09 JST（epoch 1797692987）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：7（used 39→46，remaining 4954）
- 卡住 6 项（blocker_idle×2、progress_stalled×1、ready_unclaimed×1、stale_entity×2）

## 卡住 6 项

- [progress_stalled] 板行 4902 （ops#674）#4902（owner bai11）进度停滞：最后进度 1797687408（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/4902.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 4939 #4939（owner pool）等 #4902（owner bai11，doing）已 110 分钟，#4902 自 updated 起静默 93 分钟；下游共 2 行受影响（#4939、#4999）（owner bai11）
  - 建议：催 bai11 推进或收口 #4902（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 4999 #4999（owner bai11）等 #4902（owner bai11，doing）已 94 分钟，#4902 自 updated 起静默 93 分钟；下游共 2 行受影响（#4939、#4999）（owner bai11）
  - 建议：催 bai11 推进或收口 #4902（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [stale_entity] 板行 4793 （ops#673）ops#673（单）非阻塞静默超 1.5 小时（起算=1797673800，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「白十二复盘自查：18:00 逐 blob 批量写＋全员自查链」，活行 #4793、#5079、#5080、#5081、#5082、#5083、#5084、#5085、#5086、#5087、#5088、#5089、#5090、#5091、#5092（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）
- [stale_entity] 板行 4808 （ops#674）ops#674（单）非阻塞静默超 1.5 小时（起算=1797687204，逐可行动行 max(最后更新, 解锁/实质板面活动) 取最早段，ops#650/#668）「规范双边化：大批量文件读写严禁逐文件＋单边表述全扫」，活行 #4808、#4902、#4939、#4999、#5072（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
