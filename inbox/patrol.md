# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:07 JST（epoch 1797671221）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 10→12，remaining 4988）
- GitHub 侧 22 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 16 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4CAF:16381F:404B3A:66277F:6B264943 and timestamp 2026-12-19 09:07:15 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 0C9A:21830C:3FB3F1:65B3FA:6B264943 and timestamp 2026-12-19 09:07:15 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 1C4F:93597:3F1C45:64FD91:6B264943 and timestamp 2026-12-19 09:07:15 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 848B:C25ED:3F5FA6:654E95:6B264943 and timestamp 2026-12-19 09:07:15 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2CA6:172F2D:3E0DA7:63B7BB:6B264943 and timestamp 2026-12-19 09:07:15 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID F043:3A06F6:3DCE00:63C75D:6B264943 and timestamp 2026-12-19 09:07:15 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 6407:1BD757:3FA924:65BAE4:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID E787:645EE:3DF254:63CBD0:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BA25:2A47A0:3E8913:647A0F:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 99B5:2FF024:400534:65DEE7:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID B75A:1AEFD0:3CA36A:62CF06:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 82E2:C0221:3F6F1C:658C64:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8994:122962:410792:67089F:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 8617:305012:3E1906:6407ED:6B264944 and timestamp 2026-12-19 09:07:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 311F:3C4A10:3DDFBA:63A62A:6B264944 and timestamp 2026-12-19 09:07:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#273：issues/273 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C9B9:187933:3F62B0:652346:6B264945 and timestamp 2026-12-19 09:07:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
