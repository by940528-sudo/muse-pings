# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:11 JST（epoch 1797671469）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 62→70，remaining 4930）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9906:17FB77:4056B4:669471:6B264A3A and timestamp 2026-12-19 09:11:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID FD81:334AF4:4075C6:66B0F1:6B264A3A and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9AD8:17CA8B:3FF6C4:6635E5:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8D3E:146A57:3DB3EC:63C164:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 9214:3F42DF:4134CB:679D88:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID B6AC:51ABC:3F4AC4:65387D:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C07:3EF4A7:3E9272:64A8B2:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7E6E:12D74F:402177:66552C:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 1A56:172EEC:3E57C7:64468A:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4395:14C40F:3EBF02:64EB97:6B264A3B and timestamp 2026-12-19 09:11:23 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 0DA6:30AFA1:3FB8A4:65CF4D:6B264A3B and timestamp 2026-12-19 09:11:24 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D707:21002B:3EC15F:64E886:6B264A3C and timestamp 2026-12-19 09:11:24 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8196:16381F:4092EE:669CB6:6B264A3C and timestamp 2026-12-19 09:11:24 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 6E03:CE300:3E4C2E:644E49:6B264A3C and timestamp 2026-12-19 09:11:24 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3DF7:30AFA1:3FB8D9:65CFAA:6B264A3C and timestamp 2026-12-19 09:11:24 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
