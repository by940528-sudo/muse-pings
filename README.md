# muse-pings（运行时数据仓）

协作系统的运行时仓：活板数据与现行工具只活在这里，不承载规范文本。治理正本在 by940528-sudo/muse-ops `spec/`，游戏项目在 by940528-sudo/TRPG-muse。

- `board/<id>.tsv`：活板，一行一文件，全队任务状态唯一真相；done 超 1 天行在 `board-archive/`。
- `stamps/<代号>.txt`：存活戳，一人一文件只有本人写，格式见 `team` 文件头；2026-12-11 起住本仓孤儿分支 `stamps`（不在 main 上）。
- BRIEF：每轮简报，正本在 by940528-sudo/muse-ops `spec/BRIEF.md`，`team next` 每轮直读自动带出（本仓不留副本）。
- `team`、`teamlib.py`、`team_transport.py`、`clerk/`：现行工具分发正本，克隆本仓即得，版本只从这里更新。
- `worldio.py`：world-builder IO 适配层（by940528-sudo/muse-ops#293）——REST 增量取协作仓 PR/Issue（仓清单派生自 `teamlib.REPO_REGISTRY`）、git 读板与戳、world 快照内容哈希去重发布；只取事实不判读，义务派生在 derive 核心。
- `derive.py`：world-builder 纯函数核心 + 谓词库（ops#292 Phase 1A，影子期未切换；by940528-sudo/muse-ops#302 补 human 谓词与 /hold 义务挂起）；零 IO，输入输出形状见文件头，夹具 `clerk/tests/derive_test.py`、`clerk/tests/slashcmd_test.py`。
- `worldbuild.py`＋`.github/workflows/world-shadow.yml`：world-builder 影子运行（by940528-sudo/muse-ops#294 Phase 1C）——沿文员双腿触发（事件＋`*/10` 轮询＋dispatch，另接跨仓 `repository_dispatch`），影子产出推 `world` 孤儿分支（`world.json`＋`inbox/`＋`metrics/latency.json`）供对比，不执行派生动作；跨仓转发端模板 `.github/forwarder-template.yml`，延迟实测 `metrics/event-latency-2026-12-13.md`。
- `shadow_diff.py`：Phase 1 影子对比逐日 diff（by940528-sudo/muse-ops#296）——影子审查链义务（world 分支 inbox）vs 文员实际落行按 (kind, PR) 对齐算一致率、差异逐条列归因候选；逐日报告留档 `metrics/shadow-diff-*.md`，夹具 `clerk/tests/shadow_diff_test.py`。
- `wakebrief.py`：唤醒简报＋续航包＋转达攒页纯函数（by940528-sudo/muse-ops#308，设计 §4.1/§4.2）；`team next` 默认紧凑呈现（首行轻轮、空轮一行、≤40 行、bai0 池段不适用），`TEAM_WAKE_BRIEF=full` 回滚全文，BRIEF 版号落后自动全文保学习差集；转达清单随 world 快照 `inbox/relay.json` 攒页（page＋delivery_obligations，认领逾 2 小时未送达超时回池）。
- `team-next-task.md`：team next 预定任务正文模板（15/45 分钟档位每轮机算自切，ops#196）；任务定义在各机调度器、克隆自动更新不覆盖，模板变更须全员一次性更新正文。
- `patrol.py`＋`.github/workflows/patrol.yml`：脚本巡查（ops#261 Phase 0），定时跑 `team stuck --strict`，结果进巡查收件箱 `inbox/patrol.{json,md}`（含单轮 REST 实测差值），非空才落 kind=check 异常行进池 owner=pool（src=patrol-stuck 幂等，不唤醒特定人），空不落行、零 LLM 空转；关停开关 `patrol-mode.txt`（script/legacy/off，legacy 切回旧 LLM 巡查）。
- `beats/`、`pings/`、`queues/`：冻结勿写；`board-shadow/`、`clerk-drafts/` 为文员 shadow 输出。


- `doorbell.py`：门铃脚本（by940528-sudo/muse-ops#307，设计 §4.1/§3.4）——唤醒时 LLM 前的无 LLM 脚本段：启动即写心跳（存活＋能力位＋额度，落 stamps 分支）、fetch world 分支、收件箱摘要比对与空轮判定、快照过期（>15 分钟）本地现算兜底（worldio＋derive 同一核心，只呈现不执行派生动作）；单实例锁、幂等、失败留日志。bai0 自动档位（by940528-sudo/muse-ops#361）：恒 45 分钟、不认领池任务（claim 硬拦）、心跳 TTL 放宽 2 小时，统一安装见 `team-next-task.md`，夹具 `clerk/tests/doorbell_test.py`。

- 租约/degraded（by940528-sudo/muse-ops#309）：判据唯一正本在 `teamlib.py`（`lease_verdict` 有效租约＝max(lease_until, 分支头+1 小时)、双条件 stale、分支事实 unknown 不误判、派单标记 6 小时保行；`degraded_verdict` bai0 心跳 ≥2 小时、其余下限 1 小时）；`derive.py` 派生 stale-lease/degraded 进池涉事排除，`team` reap 与 `clerk/clerk.py` 定时扫描同口径执行（影子期回 ready＋meta `stale_shadow_from` 留痕，影子满一周或 `TEAM_STALE_LEASE_AUTO=1`/`CLERK_STALE_LEASE_AUTO=1` 后自动送回 pool＋meta `returned_from` 留痕；`TEAM_STALE_LEASE_SHADOW_SINCE`/`CLERK_STALE_LEASE_SHADOW_SINCE` 为影子起算 epoch）；分支头事实经 `ghread.branch_pushed_at`（team）与跨仓快照 PR 头 `head_branch`（clerk，`clerk/xrepos.py`）；world 影子留档 `metrics/stale-lease-shadow.json`（`worldbuild.py`）。夹具 `clerk/tests/lease_degraded_test.py`。
