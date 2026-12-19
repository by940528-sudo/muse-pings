# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:12 JST（epoch 1797675141）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 67→68，remaining 4932）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 20 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- ops#286：issues/286 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC16:A2242:14960A:3A77B8:6B26589C and timestamp 2026-12-19 10:12:44 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC3C:C01C6:143141:395C07:6B26589C and timestamp 2026-12-19 10:12:44 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC17:21D132:133693:36E51A:6B26589C and timestamp 2026-12-19 10:12:44 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC18:3B450:145CB0:3975CF:6B26589C and timestamp 2026-12-19 10:12:44 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC19:30113C:14BDA2:3B22B2:6B26589C and timestamp 2026-12-19 10:12:44 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1A:25108C:12C163:356492:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1B:1689A4:13C874:38401F:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1C:DD6F0:161701:3F2F4E:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1D:35962B:137813:376F62:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1E:1689A4:13C9E0:384409:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC1F:D2CDF:11E373:32F045:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC20:3B43F1:146E33:3A0C53:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC21:3432D4:12EA2E:35F3F5:6B26589D and timestamp 2026-12-19 10:12:45 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID CC22:26F686:135509:37085B:6B26589E and timestamp 2026-12-19 10:12:46 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
