# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:09 JST（epoch 1797671370）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：3（used 38→41，remaining 4959）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC16:3B7B5C:1148062:315DAB3:6B2649DB and timestamp 2026-12-19 09:09:47 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC17:13D913:11BB68B:32C3F79:6B2649DB and timestamp 2026-12-19 09:09:47 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC18:BF274:11B99E5:32A38CC:6B2649DB and timestamp 2026-12-19 09:09:47 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC19:B4251:11A7C4D:3282E85:6B2649DB and timestamp 2026-12-19 09:09:47 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC1A:3B4C4F:120AD7F:33782EA:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC1B:2AB336:10F004E:306ADA7:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC1C:BF274:11B9AB0:32A3AC5:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC1D:377D05:124F63C:345D69C:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC1E:1EC0AE:114361A:315FBC6:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC1F:BF274:11B9B35:32A3C25:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC20:81192:11EACF3:331D990:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC21:3B4782:1145E88:315D6AE:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC22:2C2A6D:11D305D:32E2D6A:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC23:3A27D2:113DD18:314F1DB:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID EC24:97D86:145DE5F:3ABE3D9:6B2649DC and timestamp 2026-12-19 09:09:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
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
