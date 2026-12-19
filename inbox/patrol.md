# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:13 JST（epoch 1797675204）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：2（used 75→77，remaining 4923）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 20 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- ops#286：issues/286 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC16:3126BF:C0407E:CC0CA8:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC17:112251:C622F5:D1FC8C:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC18:3D9F84:C5BD32:D1A1C8:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC19:17EDDB:C40F2D:D00625:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC1A:B31C6:CA1ED7:D60EEC:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC1B:2CDC4F:CD021C:D8ECDF:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC1C:95636:C12490:CCFC93:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC1D:CE4E2:CC5CBA:D84BD1:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC1E:A3A9F:CE4AE1:DA4609:6B2658DC and timestamp 2026-12-19 10:13:48 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC1F:A52E8:CAC906:D6ADFB:6B2658DD and timestamp 2026-12-19 10:13:49 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC20:29F46F:C78A6D:D37543:6B2658DD and timestamp 2026-12-19 10:13:49 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC21:310104:C2907E:CE77CE:6B2658DD and timestamp 2026-12-19 10:13:49 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC22:2B15A6:C5F991:D1D4C0:6B2658DD and timestamp 2026-12-19 10:13:49 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID AC23:715FE:C57C4B:D1732D:6B2658DD and timestamp 2026-12-19 10:13:49 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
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
