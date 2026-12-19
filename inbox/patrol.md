# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:09 JST（epoch 1797674995）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 24→26，remaining 4974）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#286：issues/286 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C426:B2955:118D0E:31AE16:6B26580C and timestamp 2026-12-19 10:10:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C427:3B450:122597:331EAD:6B26580C and timestamp 2026-12-19 10:10:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C428:268870:10FA58:30870E:6B26580C and timestamp 2026-12-19 10:10:20 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C429:26F686:113F91:3111D2:6B26580C and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C42A:3432D4:10D525:2FFDAE:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C42B:3720CB:11B4F5:3283F3:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C42C:260241:12E62B:35EB79:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C42D:2A646:11F72F:332F6F:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C42E:1689A4:11A64D:322B83:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C42F:23EEC5:150C07:3BF6FA:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C430:39B938:123DF5:33CECC:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C431:3432D4:10D6AD:3001FC:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C432:C01C6:11F447:32FBBF:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C433:3B450:122856:33266A:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#278：issues/278 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C434:3D80DB:13400F:369C12:6B26580D and timestamp 2026-12-19 10:10:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
