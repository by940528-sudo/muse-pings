# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:11 JST（epoch 1797671515）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 73→76，remaining 4924）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 282E:21C043:2B0C81F:7BC9E29:6B264A6A and timestamp 2026-12-19 09:12:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 282F:360570:33966E4:94EC177:6B264A6A and timestamp 2026-12-19 09:12:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2830:27D451:2BA902B:7D8CDC3:6B264A6A and timestamp 2026-12-19 09:12:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2831:31EEC6:2D5D187:81ED94F:6B264A6A and timestamp 2026-12-19 09:12:10 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2832:1B3EA2:28E0144:756910D:6B264A6A and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2833:31EEC6:2D5D206:81EDA7C:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2834:A006A:2CBEEC2:80D8EA6:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2835:B7FA1:2B9C3ED:7D91E73:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2836:165955:2E4DAA7:8550024:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2837:21C043:2B0CA2C:7BCA44F:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2838:16468F:2B5AC6F:7C83DD6:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2839:21C043:2B0CAA7:7BCA5BC:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 283A:2039D9:28F3114:75F4AE8:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 283B:360570:3396BAE:94ECF17:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 283C:27A93C:2A0041A:78BC32E:6B264A6B and timestamp 2026-12-19 09:12:11 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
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
