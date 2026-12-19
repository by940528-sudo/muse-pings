# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:06 JST（epoch 1797674775）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：8（used 3158→3166，remaining 1834）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 20 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 701F:75D48:144203D:3A13257:6B265728 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7021:2751DB:16ACCC4:4103393:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7023:BF274:14C7C0E:3B6F4F9:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7024:2AB336:13D3BE8:38C177A:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7025:A18C8:1477A07:3AA375C:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 701E:56AE9:14F4719:3C068E6:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7020:377D05:156FE7B:3D60233:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7022:1EC0AE:148AA8D:3ADB268:6B265729 and timestamp 2026-12-19 10:06:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7026:2751DB:16AD0F1:4103F84:6B265729 and timestamp 2026-12-19 10:06:34 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7027:75D48:14424F0:3A13FE9:6B26572A and timestamp 2026-12-19 10:06:34 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7028:3AE509:13DAB41:38F0949:6B26572A and timestamp 2026-12-19 10:06:34 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7029:2C1239:134CE4E:373807D:6B26572A and timestamp 2026-12-19 10:06:34 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 702A:3A27D2:1453963:3A36E7C:6B26572A and timestamp 2026-12-19 10:06:34 UTC. For more on scraping GitHub and how it may affect your rights, please review our …（截断）
- pings#278：issues/278 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 702B:75D48:14426F6:3A145FE:6B26572A and timestamp 2026-12-19 10:06:34 UTC. For more on scraping GitHub and how it may affect your rights, please review our T…（截断）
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
