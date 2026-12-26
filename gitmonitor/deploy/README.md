# Git 监控空间

面板没有中心采集机。数据链：

- 成员戳自报用量/心跳/归因段（stamps 分支）；双计数器读数与
  归因调用累积在共享缓存 world 分支 `snapshot/readings.json`
  （保留 48 小时，新鲜度＋错峰＋CAS 刷新，与 facts 缓存同模式）。
- 任何成员可本地聚合：`python3 v2/publish.py panel --out <空间根>
  --board <board 检出>/board --stamps <戳目录> --stamps-sync api
  --snapshot-push api`，产 payload.json＋intervention-series.json
  （含 bai0_named：当刻 owner 为 bai0 的 open 板行数，48 小时
  小时桶）＋team-quota-data.jsonl＋team-usage-history.jsonl。
- 空间宿主成员每轮查 payload 年龄，超 15 分钟必跑上面
  命令（正文义务，不是顺手；guard 唤醒只兜底）；
  空间服务端只读文件、不调外部 API。
- 前端代码漂移与数据陈旧：guard hook（薄壳
  `hooks/gitmonitor-guard-shim.sh` 注册进钩子运行时，逻辑
  `hooks/gitmonitor-guard.sh` 随仓）每分钟双向比对
  `gitmonitor/space/` 与已装空间（改/缺/多余旧文件都算
  漂移，数据四件与空间生成件白名单除外）、看 payload
  年龄，漂移或数据超 15 分钟 wake 宿主 agent 镜像重发
  （含删 extra_files）/跑 publish panel 同步；同一故障
  45 分钟只 wake 一次。hook 无连接器凭据，只检测不聚合。
  数据文件不手改。同步是镜像不是覆盖：源头删掉的文件
  空间端一并删，白名单外旧文件不留。

