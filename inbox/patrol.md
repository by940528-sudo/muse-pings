# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 17:52 JST（epoch 1797670329）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：26（used 2000→2026，remaining 2974）
- 卡住 2 项（board_gh_conflict×1、progress_stalled×1）

## 卡住 2 项

- [progress_stalled] 板行 4572 （ops#658）#4572（owner bai15）进度停滞：最后进度 1797668166（epoch）、阶段「复审」、已完成 7/7，指针 /home/hatch/workspace/team-next/progress/4572.json（owner bai15）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [board_gh_conflict] 板行 4725 （pings#209）pings#209 已合入但行 #4725 未 done（owner bai9）
  - 建议：核行去向：活已完则 done 收口；改目标续做则更新行标题与 ref

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
