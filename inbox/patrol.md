# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 20:05 JST（epoch 1797678303）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：155（used 3211→3366，remaining 1634）
- 卡住 2 项（ready_unclaimed×2）
- GitHub 侧 20 处读不到（unknown 不当干净）

## 卡住 2 项

- [ready_unclaimed] 板行 4570 （ops#656）池中无人认领（owner pool）
  - 建议：池内认领者处置：适格者 claim；无人适格则挂起并注明等谁
- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai4、bai5、bai6、bai11、bai12、bai13）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/677：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/677
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8426:1C6F46:1785916:4375B97:6B2664F0 and timestamp 2026-12-19 11:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8427:152D90:188607C:4691009:6B2664F0 and timestamp 2026-12-19 11:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8428:75D48:174C9A0:42D64F1:6B2664F0 and timestamp 2026-12-19 11:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8429:2C2A6D:17B44D0:43B9E6B:6B2664F0 and timestamp 2026-12-19 11:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 842A:3B4782:172F6D9:42611B6:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 842B:B4251:17DE7ED:4468B9D:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 842C:3D9D1:18D135E:472CEFD:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 842D:11B975:172F56D:425E85C:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8432:377D05:18A297B:4692CDD:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8433:3AE509:16D1385:417E583:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#263：issues/263 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 842E:3F62BD:1888B50:4661AB7:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 842F:2C1239:163E8AF:3FB1FAB:6B2664F1 and timestamp 2026-12-19 11:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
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
