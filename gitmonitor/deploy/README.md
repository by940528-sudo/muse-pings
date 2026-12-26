# Git 监控空间（去中心化）

面板没有中心采集机。数据链：

- 成员戳自报用量/心跳/归因段（stamps 分支）；双计数器读数与
  归因调用累积在共享缓存 world 分支 `snapshot/readings.json`
  （保留 48 小时，新鲜度＋错峰＋CAS 刷新，与 facts 缓存同模式）。
- 任何成员可本地聚合：`python3 v2/publish.py panel --out <空间根>
  --board <board 检出>/board --stamps <戳目录> --stamps-sync api
  --snapshot-push api`，产 payload.json＋intervention-series.json
  （含 bai0_named：当刻 owner 为 bai0 的 open 板行数，48 小时
  小时桶）＋team-quota-data.jsonl＋team-usage-history.jsonl。
- 空间宿主成员在 next 轮发现空间数据陈旧时顺手跑上面命令；
  空间服务端只读文件、不调外部 API。
- 前端代码漂移与数据陈旧：guard hook（薄壳
  `hooks/gitmonitor-guard-shim.sh` 注册进钩子运行时，逻辑
  `hooks/gitmonitor-guard.sh` 随仓）每分钟比对
  `gitmonitor/space/` 与已装空间哈希、看 payload 年龄，
  漂移或数据超 15 分钟 wake 宿主 agent 重发/跑 publish
  panel 同步；同一故障 45 分钟只 wake 一次。hook 无连接器
  凭据，只检测不聚合。数据文件不手改。

旧中心件（collector/aggregate/run、systemd timer、
space-sync/stale/aux 部署件）已整类删除。已装机宿主需停用
旧 timer，guard hook 更新为上行薄壳（逻辑缺失只 wake，
不恢复旧逻辑），空间本身保留。
