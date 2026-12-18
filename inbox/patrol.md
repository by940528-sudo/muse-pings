# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 02:42 JST（epoch 1797615752）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 265→267，remaining 4733）
- 卡住 2 项（ready_unclaimed×1、stale_entity×1）

## 卡住 2 项

- [ready_unclaimed] 板行 4483 （ops#615）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai1、bai2、bai3、bai6、bai7、bai8、bai9、bai10、bai11、bai12）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕
- [stale_entity] 板行 4342 （ops#608）ops#608（单）非阻塞但最后更新超 1.5 小时「[工具-末期] 工具重构：分层、判据单点与瘦身（ops#586 方案§6）」，活行 #4342（owner pool）
  - 建议：认领检查：先定位是不是工具问题（检测漏报、派生/门铃/文员判读错误、状态同步丢失）——是工具问题同链立行修工具、修法面向该类问题不许只修这一件；是人的等待/裁决按常例处置（落行给责任人或 gate 写明等谁、到期动作，评论不承载义务）。禁止自动评论/刷 updated 销账（ops#499 工具自优化处置口径）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 30.8min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
