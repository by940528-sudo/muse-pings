# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 20:08 JST（epoch 1797678491）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：6（used 616→622，remaining 4378）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 22 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai5、bai6、bai11、bai13）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 16 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/677：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/677
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C06:1088A1:440729:C15733:6B2665B7 and timestamp 2026-12-19 11:08:39 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C07:319532:473339:CABA9C:6B2665B7 and timestamp 2026-12-19 11:08:39 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C08:115C79:42C024:BEEBBF:6B2665B7 and timestamp 2026-12-19 11:08:39 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C09:1D846A:438168:C0C112:6B2665B7 and timestamp 2026-12-19 11:08:39 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C0A:39B938:476C88:CB6B8F:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C0B:268870:41E01F:BC9B60:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C0C:C01C6:490F2F:D06F56:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C0D:3988BC:459990:C69007:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C0E:1689A4:44CEE5:C47233:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#677：issues/677 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C0F:7521A:44E73E:C46157:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#679：issues/679 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C10:2663E1:42B334:BE2A56:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C11:2663E1:42B37E:BE2B02:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#263：issues/263 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C12:35FD42:4965B9:D115FD:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3C13:25108C:421060:BC59BE:6B2665B8 and timestamp 2026-12-19 11:08:40 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-exp：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-math：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-ops：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-pings：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-trpg：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
