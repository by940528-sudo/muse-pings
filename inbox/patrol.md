# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-20 05:50 JST（epoch 1797713429）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：6（used 249→255，remaining 4745）
- 卡住 9 项（progress_stalled×7、ready_unclaimed×1、stale_unblocked×1）

## 卡住 9 项

- [progress_stalled] 板行 5020 （ops#685）#5020（owner bai12）进度停滞：最后进度 1797711602（epoch）、阶段「等前置收口-PR300/PR306未收口保持门控」、已完成 4/5，指针 /home/hatch/workspace/team-next/progress/5020.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5072 （ops#674）#5072（owner bai11）进度停滞：最后进度 1797692755（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5072.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5130 （ops#674）#5130（owner bai11）进度停滞：最后进度 1797698182（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5130.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5138 （ops#674）#5138（owner bai11）进度停滞：最后进度 1797698188（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5138.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5163 （ops#674）#5163（owner bai11）进度停滞：最后进度 1797705812（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5163.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5173 （ops#674）#5173（owner bai11）进度停滞：最后进度 1797705819（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5173.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 5186 （ops#674）#5186（owner bai11）进度停滞：最后进度 1797705826（epoch）、阶段「awaiting-main-agent-apply-v2」、已完成 3/4，指针 /home/hatch/workspace/team-next/progress/5186.json（owner bai11）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [stale_unblocked] 板行 5213 （ops#674）#5213（owner bai11）无未满足前置，静默起算=1797707844（max(updated=1797707844, 解锁时刻)，ops#668）起超 1.5 小时未动（owner bai11）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
