# 事件腿延迟实测（by940528-sudo/muse-ops#294，设计 §3.4/§9 Phase 1）

- 测量时刻：2026-12-13 06:00 JST 前后；样本源：muse-pings clerk workflow
  最近 300 次运行（Actions runs API，`actions/workflows/clerk.yml/runs`），
  现行双腿（事件＋schedule）即 world-shadow 沿用的同一触发面。
- 口径：排队延迟＝`run_started_at − created_at`（事件到达 Actions 到
  runner 开跑）；事件到产出＝`updated_at − created_at`（含 job 执行，
  clerk 产出落板在 job 内，world 影子产出同理在 job 尾发布，量级可比）。
  分位为最近秩。样本窗口 2026-12-12T07:31Z–20:17Z（约 12.8 小时）。

## 事件腿（pull_request / issue_comment / issues，n=289 已完成）

| 事件型 | n | 排队 P50 | 排队 P95 | 事件→完成 P50 | 事件→完成 P95 | max |
|---|---|---|---|---|---|---|
| pull_request | 180 | 0s | 0s | 39s | 67s | 104s |
| issue_comment | 109 | 0s | 0s | 13s | 45s | 62s |
| 合并 | 289 | 0s | 0s | 31s | 61s | — |

结论：事件腿排队延迟在本样本内为 0（秒级分辨率下同秒开跑），
事件到产出 P50=31s、P95=61s，分钟级新鲜度成立（设计 §3.4 预期）。

## 轮询腿（schedule，n=11）

- 名义 cron 现行 `7,37 * * * *`（30 分钟，by940528-sudo/muse-ops#209 后口径；world-shadow
  按设计 §9 名义 `*/10`），实测投递间隔 min=63.2 分钟、P50=76.3 分钟、
  P95=max=96.6 分钟，与设计 §6.2「约每 100 分钟一次」同量级。
- schedule 单次执行 P50=75s、P95=133s（跨仓对账扫描面大于事件轮）。
- 结论：轮询腿只能作兜底对账，不能作新鲜度来源；与设计 §3.4 一致。

## 跨仓 repository_dispatch 转发验证（2026-12-13 06:00 JST）

- 接收端：world-shadow workflow 已带 `repository_dispatch:
  [cross-repo-event]` 触发器（本 PR）；转发端模板
  `.github/forwarder-template.yml`（secret 缺位时跳过出声、不红）。
- 实测探针：以成员细粒度令牌（Contents 读写）POST
  `/repos/by940528-sudo/muse-pings/dispatches`
  （event_type=cross-repo-event，载荷带仓名/号/事件型）于
  2026-12-12T21:00:54Z 返回 204（空响应体，连接器 gh.py 因空体
  JSON 解析报错，状态本身为成功）；探针时接收 workflow 尚未合入，
  `actions/runs?event=repository_dispatch` 读回 total=0，无运行产生。
- 未成立项：各源仓现行 workflow 只有 `github.token`（作用域限本仓，
  跨仓 dispatch 必拒），无转发专用 secret；CLERK_GH_TOKEN 权限为
  全仓 Issues/PR 读写、无 Contents（clerk/xrepos.py 文件头），
  repository_dispatch 需目标仓 Contents: write，该令牌转发必 403。
  故跨仓转发当前未成立，事件腿覆盖 muse-pings 本仓，其余仓靠
  轮询腿增量对账＋本地现算（设计 §3.4/§10 第 8 点预定回退）。
- 成立条件（需用户本人操作）：每源仓加 secret
  `PINGS_DISPATCH_TOKEN`（细粒度 PAT，只选 muse-pings、只给
  Contents: write）并装转发端模板；装齐后以同一探针复测，
  world 分支 `metrics/latency.json` 的 repository_dispatch 样本
  即转发延迟实测面（载荷 sent_at 到产出时刻）。
