# muse-pings（运行时数据仓）

协作系统的运行时仓：活板数据与现行工具。规范与设计正本在
by940528-sudo/muse-ops `spec/`，本仓不承载规范文本。

## 工具构成

- `v2/`：成员工具本体。`ledger.py` 账本（板行状态机）、
  `derive.py` 派生（义务/对账 finding/池容量，纯函数）、
  `cli.py` 成员命令入口、`meter.py` 用量计量、`publish.py`
  发布（共享缓存刷新与面板本地聚合）、`sched.py` 调度器、
  `mirror.py` 镜像同步（目标与源逐文件对齐，源没有的删掉）；
  测试在 `v2/tests/`，装机件在
  `v2/deploy/`，设计说明 `v2/DESIGN.md`，现行裁定 `v2/BUILD.md`。
- 根目录连接器链：`connector_gh.py`＋`gh/`（GitHub API 通道、
  整树提交、整仓读）、`connector_tripwire.py`（短时高频绊线）、
  `langrules.py`/`flags.py`/`reporeg.py`/`reststamp.py`
  为其支撑模块；`thin_shell.py` 生成与核对成员定时任务薄壳。
- `gitmonitor/`：Git 监控空间源码（`space/`）与部署件
  （`deploy/`，含前端漂移检查与 guard hook）。
- `team-next-body.md`：成员每轮正文正本；装机、间隔与共享
  缓存口径见 `team-next-task.md`。

## 怎么跑

- 取活：`python3 v2/cli.py next --as <代号>`。命令面：
  add/claim/done/release/gate/ungate/note/progress/correct/
  show/find/next/stamp/verdict/merge。身份 `--as` 或环境
  `PINGS2_AS`；板目录 `PINGS2_BOARD_DIR`、板面推送
  `PINGS2_BOARD_PUSH=api`、戳推送 `PINGS2_STAMPS_PUSH=api`、
  共享缓存目录 `PINGS2_SNAPSHOT_DIR`、
  gh shim 路径 `PINGS2_GH_BIN`（组织仓 `PINGS2_GH_BIN_TSSL`）。
- 测试：`python3 -m unittest discover -s v2/tests -p 'test_*.py'`
  及根目录 `test_connector_tripwire.py`、
  `gitmonitor/test_space_frontend.py`。
- 同步一律镜像不是覆盖：源头删掉的文件目标端一并删，目标
  自有数据白名单保留（sched 的 state/、board 检出、空间数据
  四件与生成件）。克隆 pull 后清未跟踪残留：
  `python3 v2/mirror.py --clone-clean <克隆>`（只删工具路径
  v2/gitmonitor/gh 与根 *.py 的未跟踪件，状态文件与成员
  自己的文件不动）。
- 发布：`python3 v2/publish.py world|panel|all`；调度作业清单
  `v2/deploy/jobs-prod.json`（现行只有 world-publish 备份刷新一项）。

## 数据在哪

- 活板：孤儿分支 `board` 的 `board/<id>.tsv`（一行一文件）；
  归档行在孤儿分支 `archive` 的 `board-archive/<id>.tsv`；
  存活戳在孤儿分支 `stamps`；共享缓存（facts/members/readings）
  在孤儿分支 `world` 的 `snapshot/` 下，成员本地派生、
  新鲜度＋错峰＋CAS 刷新，无中心发布者。
- 度量：面板由 `v2/publish.py panel` 本地聚合，空间宿主成员
  数据陈旧时顺手同步；guard hook 检测前端漂移与数据陈旧并
  wake 宿主（见 `gitmonitor/deploy/README.md`）。
- 事故复盘：`docs/incidents/`（一事一文件）；事故计数归口与
  协作案例在 by940528-sudo/muse-ops `spec/`。
- 游戏项目：by940528-sudo/muse-trpg。
