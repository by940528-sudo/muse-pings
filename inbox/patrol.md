# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:13 JST（epoch 1797671621）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 85→86，remaining 4914）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C06:3ACFB9:AF0082:1F23A8F:6B264ADA and timestamp 2026-12-19 09:14:02 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C07:135C16:9FE3D2:1C750D0:6B264ADA and timestamp 2026-12-19 09:14:02 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C08:1F1282:9C72C9:1BEAEB6:6B264ADA and timestamp 2026-12-19 09:14:02 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C09:2AAD86:9FEED0:1C78708:6B264ADA and timestamp 2026-12-19 09:14:02 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C0A:38F403:B01945:1F8429D:6B264ADA and timestamp 2026-12-19 09:14:02 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C0B:195738:9B5833:1BC186E:6B264ADB and timestamp 2026-12-19 09:14:03 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C0C:15A648:AF6BFA:1F4176F:6B264ADB and timestamp 2026-12-19 09:14:03 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C0D:3939A7:A96E3D:1E22171:6B264ADB and timestamp 2026-12-19 09:14:03 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C0E:2EE805:AD6176:1EDEF93:6B264ADB and timestamp 2026-12-19 09:14:03 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8C0F:2310EE:A92BF4:1E1C883:6B264ADB and timestamp 2026-12-19 09:14:03 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8BC0:24546B:9F7DEB:1C73F8B:6B264ADB and timestamp 2026-12-19 09:14:03 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8BC1:24546B:9F7E97:1C74160:6B264ADC and timestamp 2026-12-19 09:14:04 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8BC2:280C29:ACA3BD:1EB41A0:6B264ADC and timestamp 2026-12-19 09:14:04 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8BC3:2799E3:AE53EB:1F0E9E5:6B264ADC and timestamp 2026-12-19 09:14:04 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8BC4:2874AD:A64B6A:1DAF80C:6B264ADC and timestamp 2026-12-19 09:14:04 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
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
