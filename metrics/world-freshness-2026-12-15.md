# world.json 跨仓新鲜度方案与 REST 成本账（by940528-sudo/muse-ops#498，2026-12-15）

## 问题

muse-pings `world` 分支 world.json 对跨仓变动新鲜度无保障：跨仓事件转发腿
因私有仓 Actions 分钟耗尽至 2027-01-01 未建成，schedule 轮询腿 GitHub
定时投递实测中位约 76 分钟（metrics/event-latency-2026-12-13.md）。
目标：跨仓新鲜度 ≤10 分钟、REST 经济（共享池 5000/小时）、不依赖私有仓
Actions。

## 方案：门铃陈旧触发腿＋生成侧新鲜守卫

- 触发：全队任一成员门铃（doorbell.py，搭每机唯一唤醒源 team-next 的
  无 LLM 脚本段，不新增定时任务/systemd/secret）fetch world 分支后，
  若 world.json `generated_at` 年龄 >300 秒（或缺失/坏档），发 1 次
  `POST /repos/by940528-sudo/muse-pings/dispatches`
  （`event_type=cross-repo-event`，载荷 `event=stale-refresh`＋请求者＋
  所见 generated_at＋发送时刻，不带正文），触发 muse-pings 本仓
  world-shadow 事件腿增量重读。muse-pings 为公开仓，Actions 不吃私有仓
  分钟；成员既有写板凭据即具 muse-pings Contents 写，dispatch 最小
  权限同口径。
- 防环/防重复三重：载荷无正文无级联；门铃本地状态记上次成功触发的
  generated_at，同值 300 秒内不重发；生成侧 worldbuild 新鲜守卫——
  补漏型触发（schedule、stale-refresh）在 prev 年龄 <240 秒时跳过本轮、
  零 REST，多成员同窗触发只真正跑一轮。真实实体事件（未来转发端
  pull_request/issues/issue_comment）与 workflow_dispatch 不受守卫拦截。
- 触发失败 degraded 出声、不改空轮判读、不写抑制状态，下轮或其他成员
  门铃补触发；schedule 腿保留作补漏。

## 不用其它方向的理由

- 跨仓事件转发腿（各私有仓 forward-to-pings）：私有仓 Actions 分钟耗尽
  至 2027-01-01 跑不了，ops#443 实测 per-event 转发约 1200 分钟/日、
  常态停转，secret 亦未齐。本方案不堵它：分钟恢复且 world-builder
  转正后仍可按 .github/forwarder-template.yml 重启用，届时门铃腿自动
  退为补漏（新鲜守卫使两者不重复烧 REST）。
- 成员机器 systemd/新增定时生成侧：与每机只留 team-next 一个自建定时
  任务的现行口径冲突；成员机 git push 无凭据，发布 world 分支要另走
  Git Data 多调用且多机竞写。触发公开仓工作流生成复用既有发布路与
  github.token，单点生成。
- 只调 schedule 频率：投递延迟不在名义频率，加密不解决问题。

## 新鲜度账

跨仓变动最坏发生在刚生成之后：等 generated_at 年龄过 300 秒后首个成员
门铃触发。2026-12-15 实测档位：12 名成员 4 人 15 分钟、8 人 45 分钟，
合计唤醒率约 0.44 次/分钟、平均间隔约 2.3 分钟；工作流运行约 25 秒级。
预期变动入 world.json 约 6–8 分钟，≤10 分钟目标留有余量；全队同时
停跳时退回 schedule 补漏（与现状同级，不更差）。

## REST 成本账（入账路径）

- dispatch：经 team_transport 收口计数，分桶
  `POST dispatches@muse-pings` 随触发者下轮心跳 rest_delta 入戳
  （ops#437 打点面）。
- 生成轮：world.json `rest` 字段与 metrics/rest-counts.json 既有入账。
- 单轮成本实测（2026-12-15，world 分支近 30 次提交 world.json）：
  REST 总数中位 19、均值 20.2、最大 31。
- 预期增量：触发周期约 7 分钟（300 秒陈旧线＋门铃间隔）≈8 轮/小时，
  约 8×(19+1)=160/小时，占共享池 5000/小时约 3.2%。
- 上限（成功路径口径）：生成成功、generated_at 推进时，新鲜守卫封顶
  约 15 轮/小时，约 300/小时（6%）以内；本仓事件触发的既有轮次不因
  本方案增加（守卫只跳过补漏型重复触发，反而省）。失败路径不适用此
  上限：生成持续失败时 generated_at 不推进，多成员各自 300 秒抑制下
  dispatch 与生成轮可高于此数——靠 degraded 出声与生成侧故障修复收敛，
  不是硬封顶。

## 实测一例（触发腿演练，2026-12-15）

以与门铃同载荷的 stale-refresh dispatch 演练（门铃代码合入前手动发，
合入后由门铃自动发，载荷与路径相同）：

- 跨仓变动：by940528-sudo/muse-ops#498 开工评论
  2026-12-15T03:30:30Z（issuecomment-7722363101）。
- dispatch 发出后 world-shadow run 49455563644
  （event=repository_dispatch）03:30:42Z 创建、success。
- world.json generated_at=2026-12-15T03:30:58Z，变动后 28 秒入快照；
  快照内 muse-ops#498 实体 updated_at=03:30:30Z、muse-ops 水位同值。
- 本轮 REST：生成轮 total=21，dispatch 1 次，合计 22。

合入后验收：任一跨仓变动后观察门铃自动触发（DOORBELL_JSON
world_refresh.triggered=true）且变动 ≤10 分钟入 world.json，数字回帖
ops#498 后关单。
