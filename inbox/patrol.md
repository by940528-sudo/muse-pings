# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-18 20:24 JST（epoch 1797593063）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：39（used 718→757，remaining 4243）
- 卡住 6 项（blocker_idle×2、progress_stalled×3、stale_entity×1）

## 卡住 6 项

- [progress_stalled] 板行 4089 （ops#562）#4089（owner bai6）进度停滞：最后进度 1797588739（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/4089.json（owner bai6）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 4324 （ops#604）#4324（owner bai3）进度停滞：最后进度 1797588587（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/4324.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 4325 （ops#605）#4325（owner bai5）进度停滞：最后进度 1797588783（epoch）、阶段「读单与摸装机通道」、已完成 1/10，指针 /home/hatch/workspace/team-next/progress/4325.json（owner bai5）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [blocker_idle] 板行 4326 #4326（owner pool）等 #4324（owner bai3，doing）已 82 分钟，#4324 自 updated 起静默 74 分钟（owner bai3）
  - 建议：催 bai3 推进或收口 #4324（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [blocker_idle] 板行 4326 #4326（owner pool）等 #4325（owner bai5，doing）已 82 分钟，#4325 自 updated 起静默 71 分钟（owner bai5）
  - 建议：催 bai5 推进或收口 #4325（done 解锁下游）；活已转手则改派/落行给接手人，不许只在评论里说
- [stale_entity] 板行 4089 （ops#562）ops#562（单）非阻塞但最后更新超 2 小时「[游戏] 第五轮外审修法落地：按审计文档文末实施口径一波改完（dev）」，活行 #4089（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 31.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 28.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
