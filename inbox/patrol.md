# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 20:14 JST（epoch 1797678898）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 699→707，remaining 4293）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 19 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai5、bai6、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 13 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/677：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/677
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 282D:3B4C4F:18BA5E0:46B0092:6B266744 and timestamp 2026-12-19 11:15:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 282F:DB7AB:18D5616:4725164:6B266744 and timestamp 2026-12-19 11:15:16 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2830:81192:19079CD:479B186:6B266744 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2832:3B4C4F:18BA761:46B04C9:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2834:2C1239:16C11E9:4129E4E:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2837:B4251:186DC9D:4605ED6:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 282E:13D913:188181E:4655D6A:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2831:2A35A1:1699D15:40C19D9:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2833:2C1239:16C13A0:412A374:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2835:2C1239:16C1411:412A49F:6B266745 and timestamp 2026-12-19 11:15:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 2836:2AB336:178CD61:437F2C4:6B266745 and timestamp 2026-12-19 11:15:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- 跨仓快照失败的仓：['muse-ops', 'muse-trpg', 'muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-exp：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-math：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-ops：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-pings：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-trpg：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai10：整跳 3 次/24h，最近间隔 30.3min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
