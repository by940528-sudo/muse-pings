# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:07 JST（epoch 1797671269）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 20→23，remaining 4977）
- GitHub 侧 22 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 16 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 901E:DE6F1:9C6DE0:1BD1D74:6B264979 and timestamp 2026-12-19 09:08:09 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 901F:77547:A689A4:1DA0E6F:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9020:215171:A35B79:1D28FCF:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9021:225CE3:992C6F:1B4C6D9:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9022:2D5DAA:9CEBA5:1BF15E1:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9023:318CC2:98598D:1B2A09A:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9024:2EE805:A7288C:1DC285B:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9025:24546B:99F7AC:1B77870:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9026:15A648:A9CC68:1E417C2:6B26497A and timestamp 2026-12-19 09:08:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9027:1F1282:97269C:1AF95F4:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9028:2D5DAA:9CEE90:1BF1E3C:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9029:3CDE8E:992D5B:1B51648:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 902A:3827FC:9A08FC:1B6AD8F:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 902B:23B19A:9A6CA5:1B859A6:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 902C:87C2F:A60739:1D92E9A:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#273：issues/273 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 902D:77547:A6914B:1DA23F6:6B26497B and timestamp 2026-12-19 09:08:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
