# muse-pings（运行时数据仓）

协作系统的运行时仓：活板数据与现行工具只活在这里，不承载规范文本。治理正本在 by940528-sudo/muse-ops `spec/`，游戏项目在 by940528-sudo/muse-trpg。

- `board/<id>.tsv`：活板，一行一文件，全队任务状态唯一真相；done 超 1 天行在 `board-archive/`。
- `stamps/<代号>.txt`：存活戳，一人一文件只有本人写，格式见 `team` 文件头；2026-12-11 起住本仓孤儿分支 `stamps`（不在 main 上）。
- BRIEF：每轮简报，正本在 by940528-sudo/muse-ops `spec/BRIEF.md`，`team next` 每轮直读自动带出（本仓不留副本）。
- `team`、`teamlib.py`、`team_transport.py`、`clerk/`：现行工具分发正本，克隆本仓即得，版本只从这里更新。
- `store.py`：board/stamps/world/archive 唯一写路径（by940528-sudo/muse-ops#647）——CAS＋重试只留 `Store.transact/publish/write_file` 一处实现，三后端 `RestBackend`（成员 REST）/`GitBackend`（Actions 本地 git）/`FakeBackend`（测试/影子落盘）；team 行事务与批次台账、文员动作执行、门铃写戳、world 发布、归档批写全部换调用到此。夹具 `clerk/tests/store_test.py`。
- `ghclient.py`：Git Data 批量提交 `batch_commit` 单点（by940528-sudo/muse-ops#487）；REST 入口单点在 `team_transport`（`call_api`/`call_root`/`request_raw` 登记接口，by940528-sudo/muse-ops#609 R1），成员脚本调 REST 走登记接口、不自拼请求，免打点漏账；ghclient CLI 只留 `batch <清单.json>`。夹具 `clerk/tests/ghclient_test.py`、`clerk/tests/transport_single_test.py`。
- `connector_gh.py`：连接器共享 helper（by940528-sudo/muse-ops#486）——本机 `gh.py` shim 转调它使连接器调用入同一账本；整仓读走 `gh.py repo-read <repo> [branch]`（git 镜像/zipball 快照双通道，by940528-sudo/muse-ops#581），逐文件 GET contents/blobs 有滚动窗口绊线（提醒 15/拦截 40）指路整仓读。日常一行命令正路：`gh.py issue|pr|comments|comment|push`（stdout 纯 JSON/纯链接、状态出 stderr，`gh.py --help` 看全；by940528-sudo/muse-ops#590）。夹具 `clerk/tests/connector_gh_test.py`。
- `worldio.py`：world-builder IO 适配层（by940528-sudo/muse-ops#293）——REST 增量取协作仓 PR/Issue（仓清单派生自 `teamlib.REPO_REGISTRY`）、git 读板与戳、world 快照内容哈希去重发布；只取事实不判读，义务派生在 derive 核心。
- `derive.py`：world-builder 纯函数核心 + 谓词库（ops#292 Phase 1A，影子期未切换；by940528-sudo/muse-ops#302 补 human 谓词与 /hold 义务挂起）；零 IO，输入输出形状见文件头，夹具 `clerk/tests/derive_test.py`、`clerk/tests/slashcmd_test.py`。
- `worldbuild.py`＋`.github/workflows/world-shadow.yml`：world-builder 影子运行（by940528-sudo/muse-ops#294 Phase 1C）——沿文员双腿触发（事件＋`*/10` 轮询＋dispatch，另接跨仓 `repository_dispatch`），影子产出推 `world` 孤儿分支（`world.json`＋`inbox/`＋`metrics/latency.json`）供对比，不执行派生动作；延迟实测 by940528-sudo/muse-ops `archive/metrics/event-latency-2026-12-13.md`。
- derive 独立正确性回放验收门（by940528-sudo/muse-ops#646）：人工标注边界用例集 `clerk/tests/derive_replay_cases.json`（每例带事故/历史出处）＋运行器 `clerk/tests/derive_replay_test.py`，derive 输出与期望逐例精确相等、任一不等即红，离线运行。
- `wakebrief.py`：唤醒简报＋续航包＋转达攒页纯函数（by940528-sudo/muse-ops#308，设计 §4.1/§4.2）；`team next` 默认紧凑呈现（首行轻轮、空轮一行、≤40 行、bai0 池段不适用），`TEAM_WAKE_BRIEF=full` 回滚全文，BRIEF 版号落后自动全文保学习差集；转达清单随 world 快照 `inbox/relay.json` 攒页（page＋delivery_obligations，认领逾 2 小时未送达超时回池）。
- `team-next-task.md`：team next 预定任务正文模板（间隔按身份恒定：其余 15 分钟、bai0 45 分钟，板行 3384 裁定；不按 √t 机算自切，√t 只作引擎路由/claim 额度门）；任务定义在各机调度器、克隆自动更新不覆盖，模板变更须全员一次性更新正文并一次性设 schedule 带读回。
- `patrol.py`：脚本巡查（ops#261 Phase 0；ops#615 R7 起并入文员 15 分钟轮、独立 patrol.yml 已撤），随 clerk 定时轮跑 `team stuck --strict`，结果进巡查收件箱 `inbox/patrol.{json,md}`（含单轮 REST 实测差值），非空才落 kind=check 异常行进池 owner=pool（src=patrol-stuck 幂等，不唤醒特定人）；单/PR 级久未更新（ops#499，stuck stale_entity：非阻塞 open 单/PR 最后更新超 1.5 小时）按对象各落 pool 检查行（src=patrol-stale-entity:<ref>＋meta detected_at 机读标记供按小时复算，处置先定位工具问题、是就同链立行修工具），不进聚合行；空不落行、零 LLM 空转（旧 LLM 巡查 legacy 路径已按 by940528-sudo/muse-ops#310 删除清单退役）。
- `tools/`：度量脚本，不进运行时分层——`metrics_daily.py`（每日五个数页，worldrun 注入 worldbuild）、`stats_extract.py`（转移事件按需导出）、`reconcile.py`（REST 对账口径，外部配额同步把 `tools/` 加入 sys.path 后 import）。大快照与一次性度量报告在 by940528-sudo/muse-ops `archive/metrics/`；本仓 `metrics/` 只留文员活时钟 `rest-clerk.json`、`last-full-scan.json`（world 分支 `metrics/` 是另一命名空间：latency/rest-counts/每日页）。
- `beats/`、`pings/`、`queues/`：冻结勿写。


- `doorbell.py`：门铃脚本（by940528-sudo/muse-ops#307，设计 §4.1/§3.4）——唤醒时 LLM 前的无 LLM 脚本段：启动即写心跳（存活＋能力位＋额度，落 stamps 分支）、fetch world 分支、收件箱摘要比对与空轮判定、快照过期（>15 分钟）本地现算兜底（worldio＋derive 同一核心，只呈现不执行派生动作）；单实例锁、幂等、失败留日志。bai0 自动档位（by940528-sudo/muse-ops#361）：恒 45 分钟、不认领池任务（claim 硬拦）、心跳 TTL 放宽 2 小时，统一安装见 `team-next-task.md`，夹具 `clerk/tests/doorbell_test.py`。
- `gates/mech_gates.py`＋`.github/workflows/mech-gates.yml`：机械门禁（by940528-sudo/muse-ops#643）——board schema lint（列数/枚举/文件名＝id，仓根散落行文件一并红）＋体量门（函数 ≤120 行、文件 ≤1000 行，存量灰名单 `gates/size_baseline.json` 只许缩不许增，口径见模块头）；board/** 与代码改动时 CI 跑，夹具 `clerk/tests/mech_gates_test.py`。
