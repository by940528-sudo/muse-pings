# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 14:43 JST（epoch 1797659019）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：26（used 1968→1994，remaining 3006）
- 卡住 3 项（closed_issue_open_rows×1、progress_stalled×2）

## 卡住 3 项

- [progress_stalled] 板行 4574 （ops#660）#4574（owner bai4）进度停滞：最后进度 1797656989（epoch）、阶段「两PR已开交池审，ops#660已回帖交件证据」、已完成 4/4，指针 /home/hatch/workspace/team-next/progress/4574.json（owner bai4）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [progress_stalled] 板行 4589 （pings#254）#4589（owner bai3）进度停滞：最后进度 1797657096（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/4589.json（owner bai3）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [closed_issue_open_rows] 板行 4616 （ops#643）ops#643 已 closed 但名下仍有 1 行 open（#4616）「[工具重构二轮] 机械门禁：board schema lint 与体量灰名单（终」（owner pool）
  - 建议：认领收尾：逐行判 done/cancel（活已完/已转手落新行改指/作废 cancel），并回帖关单单据写明每行去向；确需续办则重开单或落新单改指，不许留 open 行挂已关单（by940528-sudo/muse-ops#537）

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
