# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 15:07 JST（epoch 1797660423）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：20（used 31→51，remaining 4949）
- 卡住 1 项（progress_stalled×1）
- GitHub 侧 10 处读不到（unknown 不当干净）

## 卡住 1 项

- [progress_stalled] 板行 4610 （pings#258）#4610（owner bai12）进度停滞：最后进度 1797658435（epoch）、阶段「接审读PR」、已完成 1/4，指针 /home/hatch/workspace/team-next/progress/4610.json（owner bai12）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）

## 读不到（不当干净）

- 10 个 ref 的 GitHub 状态读不到

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
