# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 18:10 JST（epoch 1797671416）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：5（used 43→48，remaining 4952）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D023:1606BF:3DD1BF:639603:6B264A06 and timestamp 2026-12-19 09:10:30 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#654：issues/654 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D024:315D71:3F870B:65CE6F:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D025:1188EB:3E2E3F:641F81:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D026:34B909:3F3ADE:653667:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D027:2B7261:3DBF2B:63C52C:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D028:1E0C8C:4025A9:66404B:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D029:12D74F:40160A:663FF1:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D02A:1DC205:3F9852:65C17A:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D02B:2B5AC1:407AF9:668814:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#209：issues/209 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D02C:6A90F:3F81FA:658271:6B264A07 and timestamp 2026-12-19 09:10:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D02D:66518:4150C5:676DDF:6B264A08 and timestamp 2026-12-19 09:10:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#267：issues/267 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D018:B0BEC:320E65:3E2D0D:6B264A08 and timestamp 2026-12-19 09:10:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#269：issues/269 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D019:3235F6:342B2D:403DEB:6B264A08 and timestamp 2026-12-19 09:10:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#270：issues/270 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D01A:2E2054:3A0D08:461F6F:6B264A08 and timestamp 2026-12-19 09:10:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID D01B:2FA043:457849:5188B7:6B264A08 and timestamp 2026-12-19 09:10:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
