# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:07 JST（epoch 1797674829）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：6（used 4→10，remaining 4990）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#286：issues/286 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC16:F479F:EB4A0:29D021:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Term…（截断）
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC17:2603EF:E849E:2950C1:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC18:35962B:F3DCD:2B5C01:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC19:12BBD8:FB000:2CB239:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC1A:30113C:1021AD:2DF23E:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC1B:1C6022:F473B:2B6C97:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC1C:21D132:EF4DC:2AABFA:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC1D:1D79E4:FB55C:2CBD0B:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC1E:3B43F1:FC478:2CBCB2:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC1F:F804:EC8D4:29EEC2:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Terms…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC20:3AC85A:ECF79:2A072A:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC21:115C79:E7E79:294FCF:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC22:21D132:EF5FF:2AAF1E:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC23:39B938:FD1E8:2CD7AF:6B265769 and timestamp 2026-12-19 10:07:37 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#278：issues/278 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID BC24:3B983E:EB246:29B069:6B26576A and timestamp 2026-12-19 10:07:38 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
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
