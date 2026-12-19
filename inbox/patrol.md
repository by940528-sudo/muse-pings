# 巡查收件箱（脚本巡查 team stuck --strict）

- 生成：2026-12-19 19:14 JST（epoch 1797675261）
- 结论：非空，已落池异常行请认领处置
- 本轮 REST core 消耗（CLERK_GH_TOKEN /rate_limit 前后差）：4（used 79→83，remaining 4917）
- 卡住 2 项（progress_stalled×1、ready_unclaimed×1）
- GitHub 侧 20 处读不到（unknown 不当干净）

## 卡住 2 项

- [progress_stalled] 板行 4799 （ops#672）#4799（owner bai10）进度停滞：最后进度 1797673443（epoch）、尚无进度上报，指针 /home/hatch/workspace/team-next/progress/4799.json（owner bai10）
  - 建议：owner 核子 agent/长跑存活：活着就 team progress 上报进度续心跳；已死或超时就凭进度文件接续或 claim 接管收口，不许只刷 updated 销账（by940528-sudo/muse-ops#594）
- [ready_unclaimed] 板行 4803 （ops#672）广播行未关（按设计不认领；无预期等待窗，落行即出声；缺席 bai0、bai11）（owner pool）
  - 建议：齐则带 --close-broadcast 认领关行，未齐催缺席成员 team share 登记份额；确属误建cancel --reason <说明链接> 销行留痕

## 读不到（不当干净）

- 14 个 ref 的 GitHub 状态读不到
- ops#286：issues/286 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 303E:2A646:15CE32:3E270B:6B265911 and timestamp 2026-12-19 10:14:41 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#310：issues/310 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 303F:2229FC:153825:3C8B5D:6B265911 and timestamp 2026-12-19 10:14:41 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#655：issues/655 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3040:3D80DB:178C4C:42DA80:6B265911 and timestamp 2026-12-19 10:14:41 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#656：issues/656 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3041:1C6022:159A60:3D7AAA:6B265911 and timestamp 2026-12-19 10:14:41 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#657：issues/657 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3042:287F7A:1595F4:3D5900:6B265911 and timestamp 2026-12-19 10:14:42 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#658：issues/658 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3043:2A43F4:16C0C2:40B711:6B265912 and timestamp 2026-12-19 10:14:42 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#661：issues/661 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3044:26F686:1517FE:3C0B43:6B265912 and timestamp 2026-12-19 10:14:42 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#662：issues/662 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3045:3AC85A:1501E0:3BB9C8:6B265912 and timestamp 2026-12-19 10:14:42 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#663：issues/663 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3046:319532:15D172:3DF5A3:6B265912 and timestamp 2026-12-19 10:14:42 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#671：issues/671 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3047:2A43F4:16C390:40BF49:6B265912 and timestamp 2026-12-19 10:14:43 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#672：issues/672 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3048:D2CDF:137B6E:3766BF:6B265913 and timestamp 2026-12-19 10:14:43 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
- ops#673：issues/673 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 3049:2A43F4:16C522:40C3A2:6B265913 and timestamp 2026-12-19 10:14:43 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- ops#674：issues/674 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 304A:2D5FFF:15F9C0:3EB10D:6B265913 and timestamp 2026-12-19 10:14:43 UTC. For more on scraping GitHub and how it may affect your rights, please review our Te…（截断）
- pings#275：issues/275 HTTP 403: API rate limit exceeded for user ID 365942014. If you reach out to GitHub Support for help, please include the request ID 304B:FA1E1:1571E1:3CDB28:6B265913 and timestamp 2026-12-19 10:14:43 UTC. For more on scraping GitHub and how it may affect your rights, please review our Ter…（截断）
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
