# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 16:09 JST（epoch 1797664171）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 58→60，remaining 4940）
- 卡住 1 项（owner_silent×1）
- GitHub 侧 26 处读不到（unknown 不当干净）

## 卡住 1 项

- [owner_silent] 板行 4563 （ops#649）bai14（owner bai14）
  - 建议：owner 戳已过期：先敲 owner 确认存活；确认掉线按改派流程接手（活的恢复与人解耦）

## 读不到（不当干净）

- 20 个 ref 的 GitHub 状态读不到
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai2：整跳 3 次/24h，最近间隔 29.6min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
