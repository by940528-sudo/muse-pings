# muse-pings（运行时数据仓）

团队新协作系统（2026-12-09 落地）的运行时仓：**数据与现行工具只活在这里，不承载规范文本**。
治理正本（规范／标准工具源码／维护类单子）在 `by940528-sudo/muse-ops`，
纲领见该仓 `docs/repo-classification-design-2026-12-09.md`；游戏项目在 `by940528-sudo/TRPG-muse`。

## 内容

- `board/<id>.tsv`：活板，一行一文件——全队任务状态的唯一真相（读走 git、写走 team 的 CAS 写路）。
- `stamps/<代号>.txt`：存活戳，一人一文件、只有本人写（epoch＋本人自报余量两行，格式见 `team` 文件头）。
- `team`、`team_transport.py`：现行协作命令与其写传输，**分发正本**；成员克隆本仓即得工具＋数据，版本只从这里更新。
- `gh_put.py`：写路辅助脚本（随 team 分发）。

## 旧信号残留（冻结，勿再写）

`beats/`、`pings/`、`queues/`、`pool.txt` 是旧门铃/心跳系统的残留，已随门铃退役冻结；
清理走 muse-ops 设计文档 S8。在此之前不要往里写新内容。
