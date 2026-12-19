# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 20:09 JST（epoch 1797678550）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：4（used 633→637，remaining 4363）
- 卡住 1 项（ready_unclaimed×1）
- GitHub 侧 21 处读不到（unknown 不当干净）

## 卡住 1 项

- [ready_unclaimed] 板行 4808 （ops#674）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai5、bai6、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 15 个 ref 的 GitHub 状态读不到
- https://github.com/by940528-sudo/muse-ops/issues/677：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/677
- https://github.com/by940528-sudo/muse-ops/issues/679：ref 认不出：https://github.com/by940528-sudo/muse-ops/issues/679
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4810:2D7E52:47B180:559DEA:6B2665EC and timestamp 2026-12-19 11:09:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4811:310E38:3C767F:4A6638:6B2665EC and timestamp 2026-12-19 11:09:32 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4812:2D45A5:3D64E8:4B4B56:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4813:2F372A:3856B0:464634:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4815:3ED758:43D871:51C9BA:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4809:2DD4A2:44EB73:52D8D5:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 480E:30D7C3:380777:45F16A:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4814:699D3:3E7237:4C672C:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4816:3092D8:39D669:47BAA4:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#677：issues/677 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4817:2F07AB:3D456A:4B3B30:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#679：issues/679 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4818:2FF5A1:38C371:46A5DD:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#256：issues/256 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 4819:2D1B80:3AE549:48DC6D:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#272：issues/272 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 481A:1AF462:3FF690:4DD7EB:6B2665ED and timestamp 2026-12-19 11:09:33 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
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
