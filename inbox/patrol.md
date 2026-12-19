# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:08 JST（epoch 1797671321）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 30→33，remaining 4967）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3424:E437D:A222FD:1CE6D9A:6B2649A9 and timestamp 2026-12-19 09:08:57 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3426:23B19A:9B2B20:1BA7CCC:6B2649A9 and timestamp 2026-12-19 09:08:57 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3427:2AAD86:9B0D9A:1B99A25:6B2649A9 and timestamp 2026-12-19 09:08:57 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3428:2AAD86:9B0E02:1B99B47:6B2649A9 and timestamp 2026-12-19 09:08:57 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3429:3ACFB9:A9E2FD:1E3A736:6B2649A9 and timestamp 2026-12-19 09:08:57 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342B:A6F66:9122A1:19EFB83:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342C:38F403:AA1D48:1E70EF5:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342D:280C29:A7AD8C:1DD1A4B:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342E:2874AD:A10846:1CBDF4A:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 342F:23497D:98B9F1:1B40A07:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3430:280C29:A7AEC6:1DD1DAD:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3431:2799E3:A90D93:1E1DD97:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3432:2AA346:9D8C57:1C14EA0:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3433:B1907:A169D4:1CC4302:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3434:318CC2:991277:1B4B314:6B2649AA and timestamp 2026-12-19 09:08:58 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-exp：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-math：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-ops：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-pings：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-trpg：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
