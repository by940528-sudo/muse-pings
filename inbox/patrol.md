# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:08 JST（epoch 1797674889）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：0（used 10→10，remaining 4990）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- ops#286：issues/286 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C17:2735E8:424C60:6AE499:6B26579F and timestamp 2026-12-19 10:08:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C1B:4453:430C77:6B5AAD:6B26579F and timestamp 2026-12-19 10:08:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Term…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C1D:1D9EEF:42D4E4:6B6962:6B26579F and timestamp 2026-12-19 10:08:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C23:12561:41FF0F:6A85F5:6B26579F and timestamp 2026-12-19 10:08:31 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C2C:1D7EEB:449A5E:6D1807:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C36:2F270D:4708C2:6F9E6F:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C3A:1BD757:443D52:6CF010:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C3B:37F501:4387A0:6BF7B0:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C3E:1A7CA7:449F39:6D5558:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C16:768E8:42FB12:6B749D:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C18:1FDBD0:422802:6AB5CA:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C19:E61CC:43858B:6C4536:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C1A:1DBF05:428D3D:6B1860:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C1C:3DA034:443DB7:6CB9F3:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#278：issues/278 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4C1E:365175:447608:6CED96:6B2657A0 and timestamp 2026-12-19 10:08:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
