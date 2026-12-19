# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:04 JST（epoch 1797674695）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：12（used 3137→3149，remaining 1851）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 20 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3427:3BBE65:CE6E5:24AD9A:6B2656E0 and timestamp 2026-12-19 10:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3428:3720CB:D5FAA:261AC6:6B2656E0 and timestamp 2026-12-19 10:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342D:FA1E1:D41A8:258EB3:6B2656E0 and timestamp 2026-12-19 10:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Term…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342F:1A33E4:CE01A:249BE9:6B2656E0 and timestamp 2026-12-19 10:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3426:268870:CC509:246302:6B2656E0 and timestamp 2026-12-19 10:05:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3429:23BFE1:D8BDD:2662D6:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342A:2229FC:D234E:256DD1:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342B:2C6AE9:C0ABE:225CE5:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342C:C01C6:D4208:2587DE:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Term…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342E:207259:D9737:269C86:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3430:25A805:D599D:25E42D:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3431:161221:D3D15:2598BF:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3432:2D4672:DEB74:27A91E:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#278：issues/278 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3433:2D5FFF:D9A7F:26B332:6B2656E1 and timestamp 2026-12-19 10:05:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-exp：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-math：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-ops：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-pings：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-trpg：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
