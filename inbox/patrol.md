# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 21:18 JST（epoch 1797682708）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 255→258，remaining 4742）
- 卡住 2 项（ready_unclaimed×1、stale_unblocked×1）
- GitHub 侧 18 处读不到（unknown 不当干净）

## 卡住 2 项

- [stale_unblocked] 板行 4805 （ops#672）#4805（owner pool）无未满足前置，静默起算=1797677189（max(updated=1797677189, 解锁时刻)，ops#668）起超 1.5 小时未动（owner pool）
  - 建议：认领推进或指派接手人并落行；确在等前置就 gate 挂blocked_by 写明等谁、到期动作（任务不许设等待期，by940528-sudo/muse-ops#526）；结论登记 by940528-sudo/muse-ops#379。禁止为销账自动评论/刷 updated（用户 2026-12-13 23:45 亲令：治阻塞不治形式）
- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 12 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#658：issues/658 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- ops#672：issues/672 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- ops#673：issues/673 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- ops#674：issues/674 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- ops#677：issues/677 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- pings#256：issues/256 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- pings#282：issues/282 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- pings#283：issues/283 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- pings#284：issues/284 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- pings#285：issues/285 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- pings#288：issues/288 LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- muse-exp：LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- muse-math：LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- muse-ops：LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- muse-pings：LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试
- muse-trpg：LocalFactsError: world.json 本地读不到（origin/world 未 fetch 或缺失），成员侧零 REST 读不回退，稍后重试

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
