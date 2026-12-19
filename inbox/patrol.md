# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:12 JST（epoch 1797671572）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：4（used 81→85，remaining 4915）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EB43:38F40C:400A35:664125:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C0CC:1B14A8:4005EF:661E36:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BF22:54FBD:3E4453:644D13:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C503:8C673:402610:66887F:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID F411:308304:3F7CA2:659F7C:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3460:21C933:41F51D:6801AE:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BD63:334AF4:4097E9:66E6B3:6B264AA2 and timestamp 2026-12-19 09:13:06 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 715F:371A8C:40C411:66E980:6B264AA2 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID A1ED:2AB187:3FD925:65F99C:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 47B2:34B909:3F664A:657E93:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 1CF6:150B79:3FF788:6619E6:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 04E1:2430F8:4005AB:66313A:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4BE4:1D9EEF:3ECDFC:6501CA:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7A07:93597:3F94F7:65B8F5:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 6081:1D9EEF:3ECE12:6501E8:6B264AA3 and timestamp 2026-12-19 09:13:07 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
