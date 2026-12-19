# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:03 JST（epoch 1797674639）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：18（used 3114→3132，remaining 1868）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 18 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C16:371A8C:448BA6:6CE12F:6B2656A5 and timestamp 2026-12-19 10:04:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C17:17BF2C:43DB17:6C283D:6B2656A5 and timestamp 2026-12-19 10:04:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C18:19038D:430D71:6B965A:6B2656A5 and timestamp 2026-12-19 10:04:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C19:1D7EEB:44537A:6CA1F7:6B2656A5 and timestamp 2026-12-19 10:04:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C1A:31ED39:44ABFB:6CF360:6B2656A5 and timestamp 2026-12-19 10:04:21 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C1B:1A941B:410707:6969B1:6B2656A5 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C1C:CE300:41E431:6A2B46:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C1D:A6B70:4155F2:69A063:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C1E:2F3F29:42EB63:6B5727:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C1F:2A69F9:421AE1:6AB49F:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C20:1A7D58:44C3BE:6D3714:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C21:BDDA9:4B13DF:737DD6:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C22:206B65:451B2E:6D850D:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#278：issues/278 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 7C23:2F270D:46AFBF:6F170C:6B2656A6 and timestamp 2026-12-19 10:04:22 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- 跨仓快照失败的仓：['muse-btc', 'muse-exp', 'muse-math', 'muse-pings']
- muse-btc：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-exp：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-math：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403
- muse-pings：RuntimeError: XRepoSource GET issues?state=open&per_page=100&sort=updated -> 403

## 整跳检出（24h 内 ≥3 次落行给本人，板行 3294）

- bai3：整跳 3 次/24h，最近间隔 30.1min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai6：整跳 3 次/24h，最近间隔 28.5min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310
- bai8：整跳 3 次/24h，最近间隔 30.0min≈2×15min 档；建议：核本机 team-next cron schedule 与恒定间隔（其余 15m/bai0 45m）一致并读回，证据回帖 by940528-sudo/muse-ops#310

处置完 done 巡查行（src=patrol-stuck）；巡查转空会自动收尾未认领行。
