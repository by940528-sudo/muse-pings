# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 20:07 JST（epoch 1797678439）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：136（used 233→369，remaining 4631）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 22 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai5、bai6、bai11、bai13）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 16 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/677：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/677
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC16:8D61B:CFC2B1:DC578F:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC17:1DB718:CD4AD7:DA15F6:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC18:DA77:ED7F5F:FA2537:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Term…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC19:818A8:CC109F:D8B92E:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1B:A3FC6:D77072:E4188C:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1E:2D0345:D0A25D:DD52B9:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC20:1B2915:D3805B:E02E9F:6B266578 and timestamp 2026-12-19 11:07:36 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1D:1ECA69:CFE7B9:DC9996:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1F:15B8D8:D04662:DCF72A:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#677：issues/677 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1A:16C123:D60C28:E2C129:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#679：issues/679 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC22:2D3E55:E1326E:EDD18C:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC21:167535:D7912E:E4320E:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#263：issues/263 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC23:3062AE:D68468:E34409:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC26:145F81:D0B9D5:DD64C0:6B266579 and timestamp 2026-12-19 11:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
