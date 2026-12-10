# muse-pings（运行时数据仓）

协作系统的运行时仓：活板数据与现行工具只活在这里，不承载规范文本。治理正本在 by940528-sudo/muse-ops `spec/`，游戏项目在 by940528-sudo/TRPG-muse。

- `board/<id>.tsv`：活板，一行一文件，全队任务状态唯一真相（done 超 1 天行由文员归档至 `board-archive/`）。
- `stamps/<代号>.txt`：存活戳，一人一文件只有本人写，格式见 `team` 文件头。
- `BRIEF.md`：每轮简报（`team next` 自动带出），只留工具未覆盖的判断规则。
- `team`、`teamlib.py`、`team_transport.py`、`clerk/`：现行工具分发正本，克隆本仓即得，版本只从这里更新。
- `beats/`、`pings/`、`queues/`：旧信号残留，冻结勿写；`board-shadow/`、`clerk-drafts/` 为文员 shadow 输出。
