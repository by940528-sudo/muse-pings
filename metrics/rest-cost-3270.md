# team 写路 REST 成本审计（板行 3270，by940528-sudo/muse-ops#310）

## 口径与样本

- 预检出处：by940528-sudo/muse-ops#310 评论 7710900658（板行 3265）：
  近 72 小时 REST 下限 166662 / 2407 戳 = 69.2/戳，裁定线 ≤36.2；
  板提交 6.01 个/戳（claim 2208 + done 1870 + dispatch 1695 + add 1546
  + clerk archive 4570 等）。
- 分桶实测：stamps 分支 2026-12-12 起戳内 `rest_delta`
  （by940528-sudo/muse-ops#437 打点）共 542 个带增量戳聚合，
  成员侧 REST 合计 17730，均值 32.7/戳（中位 20、P90 76）。
  注意口径差：69.2 的分子是全队 REST 下限（含文员 Actions 等非成员
  面），rest_delta 只覆盖成员机经 team_transport 的调用；两数不可
  直接相减，本表只用分桶定位成员侧可砍项。
- 先例核对：muse-exp 查词「REST team 降耗」「rest_delta」「降耗」
  无命中；「REST 成本」「限流」命中 angle2-git-as-coordination 等
  外部研究，无 team 写路降耗先例可循，本件按实测分桶施工。

## 分桶实测（每带增量戳均值，前列）

| 桶 | 总量 | /戳 | 归因 |
|---|---|---|---|
| GET contents/{path}@muse-ops | 3321 | 6.13 | BRIEF 正本读：begin() 每条 team 命令都读 |
| PUT contents/{path}@muse-pings | 3179 | 5.87 | 板行 CAS 写 + 戳写（业务本体，不可砍） |
| GET branches/{branch}@muse-ops | 1272 | 2.35 | reap 分支推送事实（branch_pushed_at 逐仓查） |
| GET branches/{branch}@muse-pings | 1270 | 2.34 | 同上 |
| GET contents/{path}@muse-pings | 923 | 1.70 | 写戳/心跳前 GET sha |
| GET rate_limit@- | 802 | 1.48 | doorbell 与 team next 同轮各查一次 |
| GET issues/{n}@muse-ops 等 | 508+ | 0.94+ | ref 状态读回、worldio 现算补取 |
| GET issues@muse-{btc,exp,math,ops,pings,trpg} | 各 151 | 各 0.28 | world 过期本地现算全仓列表（doorbell+next 重复） |

## 单命令 REST 成本表（代码路径审计，改前 → 改后）

git fetch/read_state 为零 REST，不计。n＝本命令实际改动的板行数。

| 命令 | 改前 | 改后 | 砍掉的重复 |
|---|---|---|---|
| next | BRIEF 1 + rate_limit 1 + 戳 GET 1 + 戳 PUT 1 + reap PUT n + 派生收件箱（world 新鲜 0／过期现算约 6+补取） | BRIEF 1 + 戳 PUT 1 + reap PUT n + 派生（同轮缓存命中 0） | rate_limit 复用 BRIEF 响应头；戳 PUT 带 read_state 已知 blob sha；现算缓存 |
| claim（工作行） | BRIEF 1 + PUT 1 + ref 读回 1–2（关行豁免判读时再 +1–2） | PUT 1 + ref 读回 1–2 | BRIEF 只审查行场景提示需要；ref 状态同进程 60 秒缓存 |
| claim（审查行） | 同上 | BRIEF 1（成功后按需）+ PUT 1 + ref 1–2 | ref 缓存；失败 claim 不付 BRIEF |
| add / done / dispatch / note / gate / cancel / retype / correct-meta / reap | BRIEF 1 + PUT n | PUT n | begin 不再无条件读 BRIEF（这些命令不消费简报） |
| doorbell | rate_limit 1 + 心跳 GET 1 + PUT 1 + 现算（world 过期时约 6+补取） | 不变（心跳先于 fetch 为设计口径）；现算结果落缓存供紧随的 next 复用 | 与 next 的现算重复在 next 侧消除 |
| show / find / chain / load / stuck / quota | 0（git 读） | 0 | — |

另：reap 对派单保护期（6 小时）内的过期 doing 行原打至多 3 次
GET branches 查分支推送，而 lease_verdict 在保护期内根本不看分支
事实——改后跳过，判读逐字不变（branches 两桶 4.69/戳的主要
可砍部分，实际占比待合入后分桶复测）。

## 可证降幅估算（合入前，保守口径）

以预检窗板提交构成折算（分母 2407 戳）：

- 非 next/claim 写命令免 BRIEF：(done 1870 + dispatch 1695 +
  add 1546) / 2407 ≈ 2.12/戳（note/gate 等未计，实际更高）。
- next 免 rate_limit + 戳 GET：约 2/戳（每戳对应一轮 next；
  doorbell 心跳戳不经 team next，此项按 team 戳占比折算后略低）。
- claim 工作行免 BRIEF、ref 缓存、派单保护期免 branches、
  现算缓存：方向确定、量级待复测，不并入保守估算。
- 保守合计 ≈ 4/戳量级，约当 69.2 的 6%。**单靠本件到不了
  36.2 线**；须与 clerk 归档批处理（板行 3268，archive 提交
  4570 个占板提交 31.6%）等叠加。分子随工作量涨是结构事实
  （预检帖已定位），本件只砍可证重复，不改口径凑数。

## 合入后复测（验收后半）

同口径预检须合入后新窗样本：合入后跑
`metrics_phase0.py --days 3` 同脚本对照 69.2，并用 stamps
rest_delta 分桶复测上表各桶/戳是否按预期下降（重点：
GET contents@muse-ops、GET rate_limit、GET contents@muse-pings、
GET branches 两桶）。复测行已落池（见 by940528-sudo/muse-ops#310
回帖所引板行号），到期动作＝合入后 72 小时窗满或样本戳 ≥500
时跑同脚本预检并回帖对照；未满窗只报分桶不冒充判定。
