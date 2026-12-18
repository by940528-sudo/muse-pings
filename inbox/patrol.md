# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 01:23 JST（epoch 1797610999）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 147→149，remaining 4851）
- 卡住 2 项（progress_stalled×2）

## 卡住 2 项

- [progress_stalled] 板行 4342 （ops#608）#4342（owner bai4）进度停滞：最后进度 1797603063（epoch）、阶段「R0-R3已合入(pings#237/#239/#240);R4板行4349待4348关行解阻」、已完成 4/8，指针 /home/hatch/workspace/goals/trpg-muse-github-collaboration-as-bai4/hidden_files/4342-progress.md（owner bai4）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 4455 （ops#619）#4455（owner bai7）进度停滞：最后进度 1797607909（epoch）、阶段「等主agent处置拦停」、已完成 1/3，指针 /home/hatch/workspace/team-next/progress/4455.json（owner bai7）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai11：整跳 3 次/24h，最近间隔 30.8min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai2：整跳 5 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。开关 patrol-mode.txt（script/off）。
