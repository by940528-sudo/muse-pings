# Git 监控空间装机清单

正本只在仓里：`gitmonitor/space/`（空间源码）＋
`gitmonitor/deploy/space_frontend.py`（前端漂移检查）＋
`v2/publish.py`（面板本地聚合）。

装机（宿主成员一次）：
1. 用 artifact 工具从 `gitmonitor/space/` 建置空间 git-jian-kong。
2. 按 team-next-task.md 装 board/world 检出与环境。
3. 跑一轮 publish.py panel（命令见 README）把 payload 与三
   辅助文件写进空间根，打开空间核四页有数（第 4 页含
   bai0_named 统计）。
4. guard hook 注册薄壳 hooks/gitmonitor-guard-shim.sh
   （hooks.update 注册＋dry_run＋enable，只拷盘上文件不算），
   逻辑 hooks/gitmonitor-guard.sh 随仓：前端双向漂移
   （改/缺/多余旧文件，白名单除外）或数据超 15 分钟 wake
   宿主镜像重发/同步。空间同步是镜像：源没有的文件删掉，
   数据四件与生成件保留。

无 systemd timer、无中心采集机、无主/备发布者。半迁移
旧 unit 须删除（装机时逐个核、删后读回）：gitmonitor、
gitmonitor-guard、gitmonitor-stale、gitmonitor-space-sync
（后者调用已删的 space_aux_build.py，失败还会挡 payload
复制）。空间源码正本只有主克隆 gitmonitor/space/ 一份；
其他克隆里的副本不是正本，删掉或不再同步，免得两份
不一致分不清。
