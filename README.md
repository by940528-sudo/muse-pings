# muse-pings（运行时数据仓）

协作系统的运行时仓：活板数据与现行工具。规范与设计正本在
by940528-sudo/muse-ops `spec/`，本仓不承载规范文本。

## 怎么跑

- 取活：克隆本仓后 `python3 ./team next --as <代号>`；
  预定任务正文正本 `team-next-body.md`（薄壳每轮装载），装机与回退见 `team-next-task.md`，门铃见 `doorbell.py`。
- 测试：`python3 clerk/tests/<name>_test.py` 逐件跑，
  或 `python3 -m unittest discover -s clerk/tests -p '*_test.py'`；
  机械门禁见 `gates/mech_gates.py`；derive 独立正确性回放门
  `clerk/tests/derive_replay_test.py`（用例集同目录 json）。
- 跨仓 CI 复检：正本在 by940528-sudo/muse-ops
  `.github/scripts/cross-repo-ci-{lint,poll}.py`，本仓不留副本；
  以固定版本取正本后在本仓根干跑：
  `PYTHONPATH=. BOARD_ROOT=. GH_API_TRANSPORT=surrogate python3 <正本路径>/cross-repo-ci-poll.py --dry-run`

## 去哪找

- 活板：孤儿分支 `board` 的 `board/<id>.tsv`（一行一
  文件，main 上无 board/，by940528-sudo/muse-ops#685）；
  归档行在孤儿分支 `archive` 的
  `board-archive/<id>.tsv`（不在 main 上，
  by940528-sudo/muse-ops#658）；存活戳在孤儿分支 `stamps`。
- 工具：`team`、`teamlib.py`、`gh/`（GitHub 读单点与 Facts
  读模型：传输/实体/增量同步/跨仓快照/整仓读，ops#649）、
  `store.py`（board/stamps/world/archive 唯一写路径）、
  `clerk/`、`doorbell.py`；克隆本仓即得，版本只从这里更新，
  当前版号见 `team` 的 `TEAM_VER`，沿革看 git 历史。
- 度量：`tools/`（`metrics_daily.py`、`stats_extract.py`，不进运行时分层）；Git 监控空间 `gitmonitor/space/`＋面板本地聚合 `v2/publish.py panel`；大快照与一次性报告在
  by940528-sudo/muse-ops `archive/metrics/`，本仓 `metrics/`
  只留文员活时钟。
- 事故复盘：工具事故叙事 `docs/incidents/`（一事一文件）；事故计数归口与协作案例在 by940528-sudo/muse-ops `spec/治理层/事故台账.md`、`spec/参考层/协作案例册.md`，三处互引不重复写。
- 规矩与设计：by940528-sudo/muse-ops `spec/`（每轮简报
  `spec/BRIEF.md`；分层与判据单点登记
  `spec/参考层/工具重构-分层与判据单点清单.md`；
  查询面口径 `spec/参考层/team查询面设计.md`）。
- 游戏项目：by940528-sudo/muse-trpg。
