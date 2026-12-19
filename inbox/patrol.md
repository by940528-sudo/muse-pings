# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 20:12 JST（epoch 1797678723）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：1（used 679→680，remaining 4320）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 19 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai5、bai6、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 13 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/677：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/677
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C01E:165955:357EAA4:9A37C9A:6B266691 and timestamp 2026-12-19 11:12:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C01F:2039D9:2ECEB6A:86FEAB3:6B266691 and timestamp 2026-12-19 11:12:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C020:1D6638:2F789F1:886EA86:6B266691 and timestamp 2026-12-19 11:12:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C021:27A93C:2FFE91A:8A09A1B:6B266691 and timestamp 2026-12-19 11:12:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C022:16468F:3156758:8DCF425:6B266691 and timestamp 2026-12-19 11:12:17 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C023:893EB:307559B:8B5F038:6B266692 and timestamp 2026-12-19 11:12:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C026:A006A:3346D3E:93D0241:6B266692 and timestamp 2026-12-19 11:12:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C024:165955:357EC94:9A381F1:6B266692 and timestamp 2026-12-19 11:12:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C028:1FFBD5:31700BF:8E24DD9:6B266692 and timestamp 2026-12-19 11:12:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C025:1592FF:327D9E5:9145372:6B266692 and timestamp 2026-12-19 11:12:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID C027:C70A8:340D5CA:959C2CB:6B266692 and timestamp 2026-12-19 11:12:18 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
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
